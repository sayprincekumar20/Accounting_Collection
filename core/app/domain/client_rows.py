"""The clients built from Zoho, written in the row shape the dashboard already reads (so the pages can use Zoho data
without changing). Business rules come from clients_build; nothing is read from n8n."""

import json
from typing import Any

from app.domain.groups import company_key


def to_dashboard_row(
    client: dict[str, Any], excluded_by_company: dict[str, set[str]], now_iso: str
) -> dict[str, Any]:
    """One client as a row: branches with their invoices (JSON text), 'excluded' set from the approval's unticked list."""
    excluded = excluded_by_company.get(company_key(client["client_id"]), set())
    branches = []
    for b in client["branches"]:
        details = [
            {
                "invoice_number": d["invoice_number"], "invoice_date": d["invoice_date"], "due_date": d["due_date"],
                "amount": d["amount"], "balance": d["balance"], "status": d["status"], "po_number": d["po_number"],
                "counter_date": d["counter_date"] or "", "rule_due_date": d["rule_due_date"] or "", "excluded": d["invoice_number"] in excluded,
            }
            for d in b["details"]
        ]  # fmt: skip
        branches.append(
            {
                "branch_name": b["branch_name"],
                "overdue_total": b["overdue_total"],
                "current_total": b["current_total"],
                "invoice_details": json.dumps(details),
            }
        )
    invoice_numbers = [
        d["invoice_number"] for b in client["branches"] for d in b["details"] if d["invoice_number"]
    ]
    return {
        "client_id": client["client_id"], "client_name": client["client_name"], "parent_name": client["client_name"],
        "status": "ACTIVE", "source": "ZOHO", "email": client["email"], "phone": client["phone"],
        "contact_person": client["contact_person"], "segment": client["segment"], "ar_owner": client["ar_owner"],
        "sales_person": client["sales_person"], "collection_schedule": client.get("collection_schedule", ""), "credit_terms": client["credit_terms"],
        "credit_limit": client["credit_limit"], "collection_amount": client["collection_amount"],
        "overdue_total": client["overdue_total"], "current_total": client["current_total"],
        "due_date": client["due_date"] or "", "invoice_numbers": ", ".join(invoice_numbers),
        "branch_customer_ids": ",".join(client["branch_customer_ids"]), "branches_data": json.dumps(branches),
        "bill_to_parent_ids": ",".join(client.get("bill_to_parent_ids", [])),
        "internal_account": client["internal_account"], "sales_team": client.get("sales_team"), "employee_account": client.get("employee_account", False),
        "viber_available": client["viber_available"], "gmail_available": client["gmail_available"],
        "whatsapp_available": client["viber_available"], "messenger_available": False,
        "updatedAt": now_iso,
    }  # fmt: skip
