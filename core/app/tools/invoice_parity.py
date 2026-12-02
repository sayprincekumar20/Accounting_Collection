"""Compares the backend's live invoice copy (loaded from Zoho) with the invoices inside n8n's clients table.

READ-ONLY. First land the n8n table:  python -m app.tools.import_n8n --tables clients
Then:                                  python -m app.tools.invoice_parity

Per invoice number: present on one side only, or present on both with a different balance.
"""

import json
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.domain.common import parse_json, s
from app.models import Invoice, N8nRow


def n8n_invoices(rows: list[dict[str, Any]]) -> dict[str, float]:
    """invoice number -> balance, from every client row's branches (the same data the dashboard shows)."""
    out: dict[str, float] = {}
    for row in rows:
        branches = parse_json(row.get("branches_data"), [])
        for b in branches if isinstance(branches, list) else []:
            details = parse_json(b.get("invoice_details"), [])
            for d in details if isinstance(details, list) else []:
                number = s(d.get("invoice_number"))
                if number:
                    try:
                        out[number] = round(float(d.get("balance") or 0), 2)
                    except (TypeError, ValueError):
                        out[number] = 0.0
    return out


def compare(n8n: dict[str, float], backend: dict[str, float]) -> dict[str, Any]:
    only_n8n = sorted(set(n8n) - set(backend))
    only_backend = sorted(set(backend) - set(n8n))
    both = set(n8n) & set(backend)
    different = sorted(n for n in both if abs(n8n[n] - backend[n]) > 0.01)
    return {
        "n8n_invoices": len(n8n), "n8n_total": round(sum(n8n.values()), 2),
        "backend_invoices": len(backend), "backend_total": round(sum(backend.values()), 2),
        "in_both": len(both), "only_in_n8n": len(only_n8n), "only_in_backend": len(only_backend),
        "different_balance": len(different),
        "examples_only_n8n": only_n8n[:10], "examples_only_backend": only_backend[:10],
        "examples_different": [(n, n8n[n], backend[n]) for n in different[:10]],
    }  # fmt: skip


def main() -> int:
    with Session(get_engine()) as session:
        rows = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "clients"))]
        if not rows:
            print("No n8n clients landed: run  python -m app.tools.import_n8n --tables clients  first")
            return 1
        inv = session.scalars(select(Invoice).where(Invoice.deleted.is_(False), Invoice.balance > 0))
        backend = {
            i.invoice_number: float(i.balance or 0) for i in inv if i.invoice_number and i.status != "void"
        }
    print(json.dumps(compare(n8n_invoices(rows), backend), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
