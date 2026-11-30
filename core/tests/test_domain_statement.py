import json

import pytest

from app.domain.common import dumps
from app.domain.statement import money, statement_data, us_date

TODAY = "2026-11-28"


def inv(number, bal, *, date="2026-10-08", due="2026-10-09", status="OVERDUE", amount=None, **extra):
    return {
        "invoice_number": number,
        "balance": bal,
        "amount": bal if amount is None else amount,
        "invoice_date": date,
        "due_date": due,
        "status": status,
        **extra,
    }


def client(invoices, name="ACME FOODS", branch="ACME MAIN", **extra):
    return {"client_id": f"{name}___a@b.co", "client_name": name,
            "branches_data": dumps([{"branch_name": branch, "invoice_details": dumps(invoices)}]), "excluded_invoices_data": "", **extra}  # fmt: skip


def test_the_real_test_account_statement_has_the_same_content_as_n8n_makes_today():
    row = (
        json.loads(open("/tmp/test_pre.json").read()) if False else None
    )  # the live row is not kept in the repository
    invoices = [
        inv("TEst", 10, date="2026-10-08", due="2026-10-09"),
        inv("test sampleee", 1.12, date="2026-09-29", due="2026-09-29"),
        inv("ONGOING TEST", 300, date="2026-06-02", due="2026-06-02"),
    ]
    d = statement_data(client(invoices, "ZOHO FORM TEST ACCOUNT", "ZOHO FORM TEST ACCOUNT"), [], TODAY)
    # n8n's PDF of Nov 28: oldest first, M/D/YYYY, TOTAL 311.12
    assert [(r["si"], r["date"], r["due"], r["balance"], r["status"]) for r in d["rows"]] == [
        ("ONGOING TEST", "6/2/2026", "6/2/2026", "300.00", "OVERDUE"),
        ("test sampleee", "9/29/2026", "9/29/2026", "1.12", "OVERDUE"),
        ("TEst", "10/8/2026", "10/9/2026", "10.00", "OVERDUE"),
    ]
    assert (d["overdue"], d["current"], d["total"], d["as_of"]) == ("311.12", "-", "311.12", "11/28/2026")
    assert d["rows"][0]["branch"] == "ZOHO FORM TEST ACCOUNT" and d["rows"][0]["type"] == "Invoice"


def test_unticked_invoices_are_left_out():
    d = statement_data(client([inv("A", 10), inv("B", 20)]), ["B"], TODAY)
    assert [r["si"] for r in d["rows"]] == ["A"] and d["total"] == "10.00"


def test_unticked_invoices_stored_by_an_earlier_approval_can_be_ticked_again():
    from app.domain.invoice_selection import apply_selection, restore

    full = restore(json.loads(client([inv("A", 10), inv("B", 20)])["branches_data"]), [])
    kept, excluded, _ = apply_selection(full, ["B"])
    row = {**client([]), "branches_data": dumps(kept), "excluded_invoices_data": dumps(excluded)}
    assert [r["si"] for r in statement_data(row, [], TODAY)["rows"]] == ["A", "B"]


def test_overdue_is_worked_out_as_of_today_and_never_goes_back():
    invoices = [inv("PAST", 5, due="2026-11-27", status="CURRENT"), inv("TODAY", 7, due="2026-11-28", status="CURRENT"),
                inv("LATER", 9, due="2026-11-29", status="CURRENT"), inv("STORED", 3, due="2027-01-01", status="OVERDUE")]  # fmt: skip
    d = statement_data(client(invoices), [], TODAY)
    assert {r["si"]: r["status"] for r in d["rows"]} == {
        "PAST": "OVERDUE",
        "TODAY": "CURRENT",
        "LATER": "CURRENT",
        "STORED": "OVERDUE",
    }
    assert (d["overdue"], d["current"], d["total"]) == ("8.00", "16.00", "24.00")


def test_numbers_and_dates_are_written_like_the_n8n_statement():
    assert money(1234567.5) == "1,234,567.50" and money(0) == "0.00"
    assert us_date("2026-10-08") == "10/8/2026" and us_date("2026-10-08T00:00:00.000Z") == "10/8/2026"
    assert us_date("") == "" and us_date("soon") == "soon"
    d = statement_data(
        client([inv("SI 33198", 1500000, amount=1500000.0, transaction_type="Credit Note")]), [], TODAY
    )
    row = d["rows"][0]
    assert row["si"] == "33198" and row["amount"] == "1,500,000.00" and row["type"] == "Credit Note"


def test_invoices_of_all_branches_are_listed_together_oldest_first_with_their_branch():
    row = {"client_id": "G___x", "client_name": "BIG GROUP", "excluded_invoices_data": "", "branches_data": dumps([
        {"branch_name": "North", "invoice_details": dumps([inv("N1", 1, date="2026-10-20")])},
        {"branch_name": "South", "invoice_details": dumps([inv("S1", 2, date="2026-10-01")])},
    ])}  # fmt: skip
    d = statement_data(row, [], TODAY)
    assert [(r["branch"], r["si"]) for r in d["rows"]] == [("South", "S1"), ("North", "N1")]


def test_the_name_falls_back_to_the_parent_then_a_default_and_nothing_to_show_is_an_error():
    assert (
        statement_data({**client([inv("A", 1)]), "client_name": "", "parent_name": "PARENT CO"}, [], TODAY)[
            "client_name"
        ]
        == "PARENT CO"
    )
    assert (
        statement_data({**client([inv("A", 1)]), "client_name": ""}, [], TODAY)["client_name"]
        == "Valued Customer"
    )
    with pytest.raises(ValueError):
        statement_data(client([inv("A", 1)]), ["A"], TODAY)


def test_the_content_hash_changes_with_what_is_printed_but_not_with_the_as_of_date_alone():
    base = statement_data(client([inv("A", 10, due="2026-12-30", status="CURRENT")]), [], "2026-11-28")
    next_day = statement_data(client([inv("A", 10, due="2026-12-30", status="CURRENT")]), [], "2026-11-29")
    assert base["content_hash"] == next_day["content_hash"] and base["as_of"] != next_day["as_of"]
    assert (
        statement_data(client([inv("A", 11, due="2026-12-30", status="CURRENT")]), [], "2026-11-28")[
            "content_hash"
        ]
        != base["content_hash"]
    )
    # the invoice turns overdue: what is printed changes, so a confirmed PDF no longer matches
    assert (
        statement_data(client([inv("A", 10, due="2026-12-30", status="CURRENT")]), [], "2026-12-31")[
            "content_hash"
        ]
        != base["content_hash"]
    )
