from app.tools.page_parity import (
    approvals_carry,
    as_n8n_shape,
    biggest_differences,
    owners_outside_team,
    sections,
    why_lost,
)


def row(cid, overdue, current=0, ids="1", sales=True, internal=False):
    return {
        "client_id": cid, "client_name": cid.split("___")[0], "status": "ACTIVE",
        "collection_amount": overdue + current, "overdue_total": overdue, "current_total": current,
        "branch_customer_ids": ids, "sales_team": sales, "internal_account": internal,
    }  # fmt: skip


def test_sections_count_clients_and_money():
    rows = [
        row("A___x", 10),
        row("B___x", 0, 5),
        row("C___x", 7, sales=False),
        row("D___x", 3, ids="1,2,3,4,5"),
    ]
    out = sections(rows, "2026-12-03")
    assert out["clients"] == 4
    assert out["sections"]["approve: overdue"] == {"clients": 1, "total": 10.0, "overdue": 10.0}
    assert out["sections"]["approve: current only"]["clients"] == 1
    assert out["sections"]["not contacted: owner not in Sales Team or internal"]["clients"] == 1
    assert out["sections"]["5+ branches: PDF only"]["clients"] == 1


def test_backend_branch_ids_list_is_turned_into_the_n8n_shape():
    assert as_n8n_shape([{"branch_customer_ids": ["1", "2"]}])[0]["branch_customer_ids"] == "1,2"


def test_approvals_for_a_company_that_vanished_are_reported():
    approvals = [
        {"client_id": "ACME___a@b.co", "client_name": "Acme", "approved": "true"},
        {"client_id": "GONE___x", "client_name": "Gone Corp", "approved": True},
        {"client_id": "NO___x", "client_name": "No", "approved": "false"},
    ]
    out = approvals_carry(approvals, [{"client_id": "ACME___phone"}])
    assert out["approved_companies_n8n"] == 2 and out["no_longer_a_company"] == 1
    assert out["examples_no_longer_a_company"] == ["Gone Corp"]


def test_internal_account_is_never_contacted_even_when_the_owner_is_in_sales():
    out = sections([row("A___x", 10, internal=True)], "2026-12-03")
    assert out["sections"]["not contacted: owner not in Sales Team or internal"]["clients"] == 1


def test_clients_without_any_contact_are_counted_apart():
    out = sections([row("A___x", 10), row("B___NOCONTACT", 4)], "2026-12-03")
    assert out["without_any_contact"] == {"clients": 1, "total": 4.0}


def test_why_an_approved_company_is_gone():
    inv = [
        {"customer_name": "Paid Corp", "balance": 0, "total": 100, "status": "paid"},
        {"customer_name": "Open Corp", "balance": 50, "total": 100, "status": "overdue"},
    ]
    why = {w["company"]: w["why"] for w in why_lost(["Nobody", "Paid Corp", "Open Corp"], inv, 1.1)}
    assert why["Nobody"].startswith("no invoice")
    assert why["Paid Corp"].startswith("has invoices but none collectible")
    assert why["Open Corp"].startswith("HAS collectible")


def test_biggest_differences_are_per_company_and_say_where_they_exist():
    n8n = [row("A___x", 10), row("B___x", 5)]
    backend = [row("A___y", 10, 3), row("C___z", 50)]
    out = biggest_differences(n8n, backend)
    assert [(r["company"], r["difference"], r["only_in"]) for r in out] == [("c", 50.0, "backend"), ("b", -5.0, "n8n"), ("a", 3.0, "both")]  # fmt: skip


def test_owners_outside_the_team_are_listed_biggest_first_without_internal_accounts():
    rows = [
        {**row("A___x", 10, sales=False), "ar_owner": "Bob"},
        {**row("B___x", 30, sales=False), "ar_owner": "Cy"},
        {**row("C___x", 5, sales=False, internal=True), "ar_owner": "Bob"},
        {**row("D___x", 7, sales=True), "ar_owner": "Ann"},
    ]
    assert owners_outside_team(rows) == [
        {"owner": "Cy", "count": 1, "total": 30.0, "clients": [{"client": "B / x", "amount": 30.0}]},
        {"owner": "Bob", "count": 1, "total": 10.0, "clients": [{"client": "A / x", "amount": 10.0}]},
    ]
