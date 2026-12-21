"""Run a Zoho Books import by hand (Dokploy > rgf-purchases > api container > terminal).

    python -m app.tools.sync import reference --by "Prince"            # accounts, taxes, terms, currencies, items, vendors
    python -m app.tools.sync import vendors --by "Prince" --max-pages 1  # a small first try
    python -m app.tools.sync remap items --by "Prince"                # rebuild links from stored data, no Zoho calls
    python -m app.tools.sync status

Reads Zoho Books only (never writes). Every call counts against the shared Zoho gate as `routine`.
"""

import argparse
import json
import sys

from app.config import get_settings
from app.db import _session_factory
from app.gate import get_gate
from app.sync.importer import import_module
from app.sync.reference import REFERENCE_ORDER, SPECS
from app.zoho_books import ZohoBooksClient


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.tools.sync")
    sub = p.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("module", choices=["reference", *SPECS])
    imp.add_argument("--by", required=True, help="your name, for the audit log")
    imp.add_argument("--restart", action="store_true", help="start again from page 1")
    imp.add_argument("--max-pages", type=int, default=None)
    rm = sub.add_parser("remap", help="rebuild columns and links from stored Zoho data (no Zoho calls)")
    rm.add_argument("module", choices=list(SPECS))
    rm.add_argument("--by", required=True)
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
    client = ZohoBooksClient(s, get_gate())
    modules = REFERENCE_ORDER if a.module == "reference" else (a.module,)
    ok = True
    with _session_factory()() as session:
        for m in modules:
            result = import_module(session, client, m, s.zoho_org_id, f"cli:{a.by}", a.restart, a.max_pages)
            print(json.dumps(result, default=str))
            ok = ok and result["status"] in ("done", "paused")
            if result["status"] == "failed":
                break
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
