"""Compares the contact the backend picks for each customer with the contact inside n8n's clients table.

READ-ONLY. Needs the n8n clients landed (python -m app.tools.import_n8n --tables clients) and the contacts loaded
(python -m app.tools.sync_contacts). Run:  python -m app.tools.contact_parity

Per n8n client (not retired): the backend's contact for the same Zoho customers (branch_customer_ids) is the same,
different, missing on one side, or the client has no usable match.
"""

import json
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.contacts import build_directory
from app.config import get_settings
from app.db import get_engine
from app.domain.common import s
from app.domain.contact_pick import digits
from app.domain.groups import is_retired
from app.models import N8nRow


def tail(phone: Any) -> str:
    """Last 10 digits: 0917..., 63917... and 917... are the same number."""
    d = digits(phone)
    return d[-10:] if len(d) >= 9 else ""


def classify(n8n: dict[str, Any], backend: list[dict[str, Any]]) -> str:
    n_email, n_phone = s(n8n.get("email")).strip().lower(), tail(n8n.get("phone"))
    b_emails = {s(b.get("email")).strip().lower() for b in backend} - {""}
    b_phones = {tail(b.get("phone")) for b in backend} - {""}
    if not backend:
        return "no backend customer (not collectible there)"
    if not (n_email or n_phone):
        return "n8n has no contact, backend has one" if (b_emails or b_phones) else "no contact on both sides"
    if not (b_emails or b_phones):
        return "backend has no contact, n8n has one"
    if (n_email and n_email in b_emails) or (n_phone and n_phone in b_phones):
        return "same"
    return "different"


def compare(rows: list[dict[str, Any]], directory: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {d["customer_id"]: d for d in directory}
    counts: dict[str, int] = {}
    examples: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if is_retired(row):
            continue
        ids = [i.strip() for i in s(row.get("branch_customer_ids")).split(",") if i.strip()]
        backend = [by_id[i] for i in ids if i in by_id]
        kind = classify(row, backend)
        counts[kind] = counts.get(kind, 0) + 1
        if kind != "same" and len(examples.setdefault(kind, [])) < 5:
            examples[kind].append({
                "client": row.get("client_name"), "n8n": [row.get("contact_person"), row.get("email"), row.get("phone")],
                "backend": [[b["contact_person"], b["email"], b["phone"], b["contact_source"]] for b in backend[:2]],
            })  # fmt: skip
    return {"n8n_active_clients": sum(counts.values()), "result": counts, "examples": examples}


def summary(full: dict[str, Any]) -> dict[str, Any]:
    """What the backend has for ALL customers with a collectible invoice, not only those n8n has."""
    sources: dict[str, int] = {}
    for r in full["rows"]:
        sources[r["contact_source"]] = sources.get(r["contact_source"], 0) + 1
    keys = (
        "customers",
        "with_email",
        "with_phone",
        "without_contact_details",
        "not_linked_to_crm",
        "inventory_not_read_yet",
    )
    return {**{k: full[k] for k in keys}, "contact_chosen_from": sources}


def main() -> int:
    with Session(get_engine()) as session:
        rows = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "clients"))]
        if not rows:
            print("No n8n clients landed: run  python -m app.tools.import_n8n --tables clients  first")
            return 1
        full = build_directory(session, get_settings())
        directory = full["rows"]
    out = compare(rows, directory)
    out["backend_directory"] = summary(full)
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
