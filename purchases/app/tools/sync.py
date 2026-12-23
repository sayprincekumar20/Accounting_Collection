"""Run a Zoho Books import by hand (Dokploy > rgf-purchases > api container > terminal).

    python -m app.tools.sync import reference --by "Prince"            # accounts, taxes, terms, currencies, items, vendors
    python -m app.tools.sync import vendors --by "Prince" --max-pages 1  # a small first try
    python -m app.tools.sync import bills --by "Prince" --since 2026-01-01   # newest first, stop at 2026
    python -m app.tools.sync remap items --by "Prince"                # rebuild links from stored data, no Zoho calls
    python -m app.tools.sync nightly --by "Prince"                    # the nightly catch-up, now (all or --module)
    python -m app.tools.sync weekly --by "Prince" --module bills       # the weekly check (marks deleted records)
    python -m app.tools.sync status

Reads Zoho Books only (never writes). Every call counts against the shared Zoho gate as `routine`.
"""

import argparse
import datetime as dt
import json
import sys

from app.config import get_settings
from app.db import _session_factory
from app.gate import get_gate, import_call_cap, sweep_call_cap
from app.sync.importer import import_module
from app.sync.specs import DOCUMENT_ORDER, REFERENCE_ORDER, SPECS
from app.zoho_books import ZohoBooksClient


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.tools.sync")
    sub = p.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("module", choices=["reference", "documents", *SPECS])
    imp.add_argument("--by", required=True, help="your name, for the audit log")
    imp.add_argument("--restart", action="store_true", help="start again from page 1")
    imp.add_argument("--max-pages", type=int, default=None)
    imp.add_argument(
        "--since",
        type=dt.date.fromisoformat,
        default=None,
        help="documents: stop once a whole page is older than this date (YYYY-MM-DD); newest first",
    )
    rm = sub.add_parser("remap", help="rebuild columns and links from stored Zoho data (no Zoho calls)")
    rm.add_argument("module", choices=list(SPECS))
    rm.add_argument("--by", required=True)
    for name, text_ in (
        ("nightly", "nightly catch-up now"),
        ("weekly", "weekly check now (marks deleted records)"),
    ):
        sp = sub.add_parser(name, help=text_)
        sp.add_argument("--by", required=True)
        sp.add_argument("--module", choices=list(SPECS), default=None, help="one module (default: all)")
    sub.add_parser("events", help="process the due webhook events once (same as the worker)")
    sub.add_parser("status")
    a = p.parse_args(argv)

    s = get_settings()
    if a.cmd == "status":
        print(
            json.dumps(
                [{"scope": u.scope, "today": u.day, "day_limit": u.day_limit} for u in get_gate().usage()]
            )
        )
        return 0
    if a.cmd == "remap":
        from app.sync.remap import remap_module

        with _session_factory()() as session:
            print(json.dumps(remap_module(session, a.module, s.zoho_org_id, f"cli:{a.by}")))
        return 0
    if a.cmd == "events":
        from app.sync.worker import run_once

        print(json.dumps(run_once()))
        return 0
    client = ZohoBooksClient(s, get_gate())
    if a.cmd in ("nightly", "weekly"):
        from app.sync import scheduled

        fn = scheduled.nightly if a.cmd == "nightly" else scheduled.weekly
        days = s.catchup_days if a.cmd == "nightly" else s.deletion_check_days
        kw = {"modules": (a.module,)} if a.module else {}
        with _session_factory()() as session:
            results = fn(
                session, client, s.zoho_org_id, f"cli:{a.by}", days, call_cap_fn=sweep_call_cap, **kw
            )
        for r in results:
            print(json.dumps(r, default=str))
        return 0 if all(r["status"] in ("done", "paused") for r in results) else 1
    modules = {"reference": REFERENCE_ORDER, "documents": DOCUMENT_ORDER}.get(a.module, (a.module,))
    ok = True
    with _session_factory()() as session:
        for m in modules:
            result = import_module(
                session,
                client,
                m,
                s.zoho_org_id,
                f"cli:{a.by}",
                a.restart,
                a.max_pages,
                since=a.since,
                call_cap_fn=import_call_cap,
            )
            print(json.dumps(result, default=str))
            ok = ok and result["status"] in ("done", "paused")
            if result["status"] == "failed":
                break
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
