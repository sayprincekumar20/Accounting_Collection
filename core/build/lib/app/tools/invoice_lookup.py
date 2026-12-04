"""Shows the stored Zoho invoices of one customer (by part of the name). READ-ONLY. Run:
    python -m app.tools.invoice_lookup winner meat
Each invoice: number, status, total, balance, invoice date, due date, last change in Zoho, and whether the backend
counts it as collectible. Use it to see why a customer is (or is not) on the Clients page.
"""

import json
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.domain.invoice_rules import is_collectible
from app.models import Invoice


def describe(i: Invoice, min_pct: float) -> dict[str, Any]:
    return {
        "customer": i.customer_name, "invoice": i.invoice_number, "status": i.status,
        "total": float(i.total or 0), "balance": float(i.balance or 0), "invoice_date": i.invoice_date,
        "due_date": i.due_date, "last_modified_in_zoho": i.last_modified, "deleted": i.deleted,
        "collectible": is_collectible(i.balance, i.total, i.status, i.deleted, min_pct),
    }  # fmt: skip


def main(argv: list[str]) -> int:
    name = " ".join(argv).strip().lower()
    if not name:
        print("Give part of the customer name, e.g.  python -m app.tools.invoice_lookup winner meat")
        return 1
    with Session(get_engine()) as session:
        rows = session.scalars(
            select(Invoice).where(Invoice.customer_name.ilike(f"%{name}%")).order_by(Invoice.due_date)
        )
        out = [describe(i, get_settings().min_balance_pct) for i in rows]
    print(json.dumps({"found": len(out), "invoices": out[:60]}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
