"""Compares the clients the backend builds from Zoho with the clients table of n8n (not retired rows).

READ-ONLY. Needs the n8n clients landed (python -m app.tools.import_n8n --tables clients). Run:
    python -m app.tools.client_parity
Per client_id (parent company + contact): present on one side only, or on both with a different amount.
"""

import json
import sys
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.contacts import build_clients
from app.config import get_settings
from app.db import get_engine
from app.domain.common import s
from app.domain.groups import is_retired
from app.models import N8nRow


def compare(n8n_rows: list[dict[str, Any]], backend: list[dict[str, Any]]) -> dict[str, Any]:
    n = {s(r.get("client_id")): r for r in n8n_rows if not is_retired(r)}
    b = {r["client_id"]: r for r in backend}
    both = set(n) & set(b)
    diff = sorted(
        k for k in both if abs(float(n[k].get("collection_amount") or 0) - b[k]["collection_amount"]) > 0.01
    )
    only_n, only_b = sorted(set(n) - set(b)), sorted(set(b) - set(n))
    return {
        "n8n_clients": len(n), "backend_clients": len(b), "in_both": len(both), "only_in_n8n": len(only_n),
        "only_in_backend": len(only_b), "different_amount": len(diff),
        "n8n_total": round(sum(float(r.get("collection_amount") or 0) for r in n.values()), 2),
        "backend_total": round(sum(r["collection_amount"] for r in b.values()), 2),
        "examples_only_n8n": only_n[:8], "examples_only_backend": only_b[:8],
        "examples_different": [(k, n[k].get("collection_amount"), b[k]["collection_amount"]) for k in diff[:8]],
    }  # fmt: skip


def parent_of(client_id: str) -> str:
    return client_id.split("___")[0]


def explain(n8n_all: list[dict[str, Any]], backend: list[dict[str, Any]]) -> dict[str, Any]:
    """Why a client is on one side only: a changed contact under the same parent, a retired parent, or really new."""
    active = {s(r.get("client_id")): r for r in n8n_all if not is_retired(r)}
    retired = {parent_of(s(r.get("client_id"))) for r in n8n_all if is_retired(r)}
    n8n_parents = {parent_of(k) for k in active}
    b = {r["client_id"]: r for r in backend}
    b_parents = {parent_of(k) for k in b}
    only_b: dict[str, list[str]] = {}
    for k in sorted(set(b) - set(active)):
        if k.endswith("___NOCONTACT"):
            why = "no contact (people or companies without an Accounting or Primary contact)"
        elif parent_of(k) in n8n_parents:
            why = "same parent exists in n8n with a DIFFERENT contact (contact changed or split)"
        elif parent_of(k) in retired:
            why = "parent is retired in n8n"
        else:
            why = "parent not in n8n at all"
        only_b.setdefault(why, []).append(k)
    only_n: dict[str, list[str]] = {}
    for k in sorted(set(active) - set(b)):
        why = "same parent exists in the backend with a DIFFERENT contact" if parent_of(k) in b_parents else "parent has nothing open in Zoho now (paid, or a test account)"  # fmt: skip
        only_n.setdefault(why, []).append(k)
    return {
        "only_in_backend": {w: {"count": len(v), "examples": v[:6]} for w, v in only_b.items()},
        "only_in_n8n": {w: {"count": len(v), "examples": v[:6]} for w, v in only_n.items()},
    }


def main() -> int:
    with Session(get_engine()) as session:
        rows = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "clients"))]
        if not rows:
            print("No n8n clients landed: run  python -m app.tools.import_n8n --tables clients  first")
            return 1
        today = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
        backend = build_clients(session, get_settings(), today)
    out = compare(rows, backend)
    out["explain"] = explain(rows, backend)
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
