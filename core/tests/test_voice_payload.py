"""What Grace is told before she dials: the same sixteen facts the n8n voice workflow sent, built from the frozen snapshot."""

from datetime import date

import pytest

from app.engine.voice_payload import build_variable_values, greeting_for, vapi_number

TODAY = date(2026, 11, 19)  # a Thursday


def snap(**kw):
    inv = {
        "number": "10001", "balance": 12345.6, "due_date": "2026-08-08", "rule_due_date": "2026-08-08",
        "customer_name": "Maria Store", "overdue": True, "counter_date": "", "credit_terms": "Net 7",
    }  # fmt: skip
    return {
        "payer": "Acme Foods Inc", "person": "MARIA SANTOS", "mobile": "09171234567", "branch_count": 1,
        "invoices": [inv | kw], "total": 12345.6, "overdue_total": 12345.6,
    }  # fmt: skip


def vals(s=None, **kw):
    return build_variable_values(s or snap(), client_id="ACME___09171234567", today=TODAY, **kw)


def test_the_sixteen_variables_are_all_present():
    v = vals()
    assert set(v) == {
        "greeting", "client_id", "client_name", "contact_person", "collection_amount", "invoice_count",
        "invoice_numbers", "invoice_list", "due_date", "credit_terms", "credit_limit", "today_date",
        "today_plus10", "date_reference_table", "trigger_source", "requested_by",
    }  # fmt: skip
    assert v["invoice_count"] == 1 and v["client_id"] == "ACME___09171234567"


def test_amount_dates_and_terms_are_spoken_forms():
    v = vals()
    assert v["collection_amount"] == "12,345.60"
    assert v["today_date"] == "Thursday, November 19, 2026"
    assert v["today_plus10"] == "Sunday, November 29, 2026"
    assert v["due_date"] == "August 8, 2026"
    assert v["credit_terms"] == "Net 7"
    assert v["credit_limit"] == "not on file"


def test_credit_terms_fall_back_to_not_on_file():
    assert vals(snap(credit_terms=""))["credit_terms"] == "not on file"


def test_invoice_line_shows_overdue_and_countered_state():
    line = vals()["invoice_list"]
    assert line == "Invoice 10001: balance PHP 12,345.60 · OVERDUE · due August 8, 2026 · not yet countered"
    countered = vals(snap(counter_date="2026-08-01"))["invoice_list"]
    assert countered.endswith("countered August 1, 2026")


def test_invoice_list_shows_branch_and_caps_at_fifteen():
    s = snap()
    s["invoices"] = [dict(s["invoices"][0], number=str(n), customer_name=f"Branch {n}") for n in range(20)]
    s["branch_count"] = 3
    lines = vals(s)["invoice_list"].splitlines()
    assert len(lines) == 16 and lines[-1] == "... and 5 more"
    assert "[Branch 0]" in lines[0]


def test_due_date_is_the_earliest_and_not_yet_due_is_not_marked_overdue():
    s = snap()
    s["invoices"] = [
        dict(s["invoices"][0], number="2", due_date="2026-12-01", rule_due_date="2026-12-01", overdue=False),
        dict(s["invoices"][0], number="1", due_date="2026-11-01", rule_due_date="2026-11-01"),
    ]
    v = vals(s)
    assert v["due_date"] == "November 1, 2026"
    assert "OVERDUE" not in v["invoice_list"].splitlines()[0]
    assert v["invoice_numbers"] == "2, 1"


def test_date_reference_table_covers_today_tomorrow_and_every_weekday():
    t = vals()["date_reference_table"]
    assert "today: Thursday, November 19, 2026" in t
    assert "tomorrow: Friday, November 20, 2026" in t
    assert "this Friday: Friday, November 20, 2026" in t
    assert "next Monday: Monday, November 23, 2026" in t
    assert "next week (no day given): Friday, November 27, 2026" in t


@pytest.mark.parametrize(
    ("person", "expected"),
    [
        ("MARIA SANTOS", "Hi Maria, this is Grace from Rare Global Food."),
        ("juan dela cruz", "Hi Juan, this is Grace from Rare Global Food."),
        ("Accounting", "Hi, this is Grace from Rare Global Food's accounts team."),
        ("Owner", "Hi, this is Grace from Rare Global Food's accounts team."),
        ("Acme Foods Inc", "Hi, this is Grace from Rare Global Food's accounts team."),
        ("", "Hi, this is Grace from Rare Global Food's accounts team."),
        ("09171234567", "Hi, this is Grace from Rare Global Food's accounts team."),
        ("a@b.com", "Hi, this is Grace from Rare Global Food's accounts team."),
    ],
)
def test_greeting_uses_a_real_first_name_only(person, expected):
    assert greeting_for(person) == expected


def test_contact_person_is_the_first_name_or_empty_when_junk():
    assert vals()["contact_person"] == "Maria"
    assert vals(snap() | {"person": "Accounting"})["contact_person"] == ""


def test_trigger_source_and_requested_by_pass_through():
    v = vals(trigger_source="RETRY", requested_by="engine")
    assert v["trigger_source"] == "RETRY" and v["requested_by"] == "engine"
    assert vals()["trigger_source"] == "WEEKLY_AUTO"


@pytest.mark.parametrize(
    ("raw", "e164"),
    [("09171234567", "+639171234567"), ("+639171234567", "+639171234567"), ("639171234567", "+639171234567"),
     ("0917 123-4567", "+639171234567"), ("9171234567", "+639171234567")],
)  # fmt: skip
def test_phone_is_normalised_to_e164(raw, e164):
    assert vapi_number(raw) == e164


@pytest.mark.parametrize("bad", ["", "12345", "abc", "+1999"])
def test_a_number_that_is_not_a_philippine_mobile_is_refused(bad):
    with pytest.raises(ValueError):
        vapi_number(bad)


def test_grace_is_given_the_credit_limit_and_terms_from_zoho(  # Prince, 15 Dec
):
    s = snap(credit_terms="") | {"credit_limit": 2000, "credit_terms": "Net 30"}
    v = vals(s)
    assert v["credit_limit"] == "PHP 2,000.00" and v["credit_terms"] == "Net 30"
    assert vals(snap() | {"credit_limit": None})["credit_limit"] == "not on file"
    assert vals(snap() | {"credit_limit": 0})["credit_limit"] == "not on file"
