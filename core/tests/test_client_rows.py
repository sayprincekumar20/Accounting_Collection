import json

from app.domain.client_rows import to_dashboard_row

CLIENT = {
    "client_id": "ACME___a@b.co", "client_name": "ACME", "preferred_channel": "EMAIL", "email": "a@b.co",
    "phone": "639171234567", "contact_person": "Ann", "collection_amount": 150.0, "overdue_total": 100.0,
    "current_total": 50.0, "due_date": "2026-11-01", "branches": [
        {"branch_name": "ACME Makati", "collection_amount": 150.0, "overdue_total": 100.0, "current_total": 50.0,
         "invoice_numbers": "1, 2", "sales_person": "S", "details": [
            {"invoice_number": "1", "invoice_date": "2026-10-01", "due_date": "2026-11-01", "amount": 100.0,
             "balance": 100.0, "status": "OVERDUE", "po_number": "P1", "counter_date": None, "rule_due_date": "2026-11-01"},
            {"invoice_number": "2", "invoice_date": "2026-12-01", "due_date": "2026-12-31", "amount": 50.0,
             "balance": 50.0, "status": "CURRENT", "po_number": "", "counter_date": "2026-12-01", "rule_due_date": "2026-12-31"}]}],
    "branch_customer_ids": ["10", "11"], "credit_terms": "Net 30", "credit_limit": 500.0, "segment": "",
    "ar_owner": "Owner", "sales_person": "S", "internal_account": False, "viber_available": True,
    "gmail_available": True, "branch_count": 1,
}  # fmt: skip


def test_row_has_the_shape_the_dashboard_reads():
    row = to_dashboard_row(CLIENT, {}, "2026-12-03T00:00:00+00:00")
    assert row["status"] == "ACTIVE" and row["collection_amount"] == 150.0
    assert row["branch_customer_ids"] == "10,11" and row["parent_name"] == "ACME"
    branches = json.loads(row["branches_data"])
    details = json.loads(branches[0]["invoice_details"])
    assert [d["invoice_number"] for d in details] == ["1", "2"] and details[1]["counter_date"] == "2026-12-01"
    assert all(d["excluded"] is False for d in details)


def test_unticked_invoices_of_the_company_are_marked_excluded():
    row = to_dashboard_row(CLIENT, {"acme": {"2"}}, "2026-12-03T00:00:00+00:00")
    details = json.loads(json.loads(row["branches_data"])[0]["invoice_details"])
    assert [d["excluded"] for d in details] == [False, True]
