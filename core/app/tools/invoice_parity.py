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

from app.config import get_settings
from app.db import get_engine
from app.domain.accounts import name_key
from app.domain.common import parse_json, s
from app.domain.groups import is_retired
from app.domain.invoice_rules import is_collectible
from app.models import Invoice, N8nRow


def n8n_details(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """invoice number -> the invoice record exactly as n8n holds it (plus the client name)."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if is_retired(row):  # n8n's INACTIVE = no open balance any more: the dashboard ignores these rows
            continue
        branches = parse_json(row.get("branches_data"), [])
        for b in branches if isinstance(branches, list) else []:
            details = parse_json(b.get("invoice_details"), [])
            for d in details if isinstance(details, list) else []:
                number = s(d.get("invoice_number"))
                if number:
                    out[number] = {**d, "_client": row.get("client_name"), "_branch": b.get("branch_name")}
    return out


def n8n_invoices(rows: list[dict[str, Any]]) -> dict[str, float]:
    """invoice number -> balance, from every client row's branches (the same data the dashboard shows)."""
    out: dict[str, float] = {}
    for row in rows:
        if is_retired(row):
            continue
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
        pct = get_settings().min_balance_pct
        inv = list(session.scalars(select(Invoice).where(Invoice.deleted.is_(False))))
        backend = {
            i.invoice_number: float(i.balance or 0)
            for i in inv
            if i.invoice_number and is_collectible(i.balance, i.total, i.status, False, pct)
        }
    result = compare(n8n_invoices(rows), backend)
    if "--explain" in sys.argv:
        result["explain"] = explain(rows)
    print(json.dumps(result, indent=1, default=str))
    return 0


def explain(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Why the two sides differ: what n8n says about the invoices only it has, and the two records side by side."""
    from collections import Counter

    det = n8n_details(rows)
    with Session(get_engine()) as session:
        stored = {i.invoice_number: i for i in session.scalars(select(Invoice)) if i.invoice_number}
    pct = get_settings().min_balance_pct
    open_back = {n for n, i in stored.items() if is_collectible(i.balance, i.total, i.status, i.deleted, pct)}
    only_n8n = [n for n in det if n not in open_back]
    only_back = [n for n in open_back if n not in det]
    diff = [
        n
        for n in det
        if n in open_back and abs(float(det[n].get("balance") or 0) - float(stored[n].balance or 0)) > 0.01
    ]
    # Where do the backend-only invoices' customers sit in n8n? (by company name, any branch)
    where: dict[str, str] = {}
    for row in rows:
        state = "retired in n8n (no open balance there)" if is_retired(row) else "active in n8n"
        names = [row.get("client_name"), row.get("parent_name")]
        branches = parse_json(row.get("branches_data"), [])
        names += [b.get("branch_name") for b in branches if isinstance(b, dict)]
        for nm in names:
            k = name_key(nm)
            if k and where.get(k) != "active in n8n":
                where[k] = state
    place: Counter[str] = Counter()
    place_total: dict[str, float] = {}
    size: Counter[str] = Counter()
    for n in only_back:
        w = where.get(name_key(stored[n].customer_name), "not in n8n at all")
        bal = float(stored[n].balance or 0)
        place[w] += 1
        place_total[w] = round(place_total.get(w, 0) + bal, 2)
        size["under 100" if bal < 100 else "100 to 1,000" if bal < 1000 else "over 1,000"] += 1
    keys = (
        "invoice_number",
        "status",
        "balance",
        "amount",
        "due_date",
        "invoice_date",
        "transaction_type",
        "_client",
    )
    return {
        "only_n8n_by_n8n_status": dict(Counter(s(det[n].get("status")) for n in only_n8n)),
        "only_n8n_by_transaction_type": dict(Counter(s(det[n].get("transaction_type")) for n in only_n8n)),
        "only_n8n_in_backend_but_closed": sum(1 for n in only_n8n if n in stored),
        "only_n8n_total": round(sum(float(det[n].get("balance") or 0) for n in only_n8n), 2),
        "only_n8n_examples": [{k: det[n].get(k) for k in keys} | {"backend": stored[n].status if n in stored else None} for n in only_n8n[:6]],
        "only_backend_by_status": dict(Counter(stored[n].status for n in only_back)),
        "only_backend_customer_in_n8n": dict(place),
        "only_backend_total_by_place": place_total,
        "only_backend_by_size": dict(size),
        "only_backend_total": round(sum(float(stored[n].balance or 0) for n in only_back), 2),
        "only_backend_examples": [{"n": n, "status": stored[n].status, "customer": stored[n].customer_name, "balance": float(stored[n].balance or 0), "due": stored[n].due_date} for n in only_back[:6]],
        "different_examples": [{"n8n": {k: det[n].get(k) for k in keys}, "backend": {"status": stored[n].status, "total": float(stored[n].total or 0), "balance": float(stored[n].balance or 0), "last_modified": stored[n].last_modified}} for n in diff[:5]],
    }  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
