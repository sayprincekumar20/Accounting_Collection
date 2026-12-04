from datetime import UTC, datetime, timedelta

from app.domain.approval_scope import approved_scope, multibranch_client_ids

CYCLE = datetime(2026, 12, 2, tzinfo=UTC)


def client(cid="ACME___a@x.ph", **over):
    base = {
        "client_id": cid,
        "client_name": "ACME",
        "internal_account": False,
        "sales_team": True,
        "branches": [
            {
                "details": [
                    {"invoice_number": "1", "balance": 100, "due_date": "2026-11-01", "status": "OVERDUE"},
                    {"invoice_number": "2", "balance": 50, "due_date": "2026-11-10", "status": "OVERDUE"},
                    {"invoice_number": "3", "balance": 0, "due_date": "2026-11-10", "status": "PAID"},
                ]
            }
        ],
    }
    return base | over


def approval(**over):
    return {
        "approved": True,
        "approved_at": CYCLE + timedelta(hours=5),
        "approved_by": "P",
        "excluded_invoices": [],
        "invoice_plan": {},
    } | over


def numbers(scope):
    return [i["invoice_number"] for i in scope["invoices"]]


def test_without_an_approval_nothing_is_in_scope():
    s = approved_scope(client(), None, cycle_start=CYCLE, multibranch=False)
    assert s["approved"] is False and s["invoices"] == [] and "not approved" in s["reason"]
    assert s["not_in_scope"] == ["1", "2"]


def test_an_approval_of_an_earlier_cycle_is_not_enough():
    old = approval(approved_at=CYCLE - timedelta(days=3))
    s = approved_scope(client(), old, cycle_start=CYCLE, multibranch=False)
    assert s["approved"] is False and "earlier cycle" in s["reason"]


def test_every_open_invoice_is_in_scope_by_default_with_all_three_channels():
    s = approved_scope(client(), approval(), cycle_start=CYCLE, multibranch=False)
    assert numbers(s) == ["1", "2"]
    assert s["invoices"][0]["channels"] == {"pdf": True, "text": True, "call": True}


def test_unticked_invoices_are_out_and_choices_apply():
    a = approval(excluded_invoices=["2"], invoice_plan={"1": {"pdf": True, "text": False, "call": False}})
    s = approved_scope(client(), a, cycle_start=CYCLE, multibranch=False)
    assert numbers(s) == ["1"] and s["not_in_scope"] == ["2"]
    assert s["invoices"][0]["channels"] == {"pdf": True, "text": False, "call": False}


def test_5_plus_branches_are_pdf_only_even_if_the_plan_says_otherwise():
    a = approval(invoice_plan={"1": {"pdf": True, "text": True, "call": True}})
    s = approved_scope(client(), a, cycle_start=CYCLE, multibranch=True)
    assert s["pdf_only"] and s["invoices"][0]["channels"] == {"pdf": True, "text": False, "call": False}


def test_internal_accounts_owners_outside_the_team_and_no_contact_are_never_in_scope():
    for over, word in (
        ({"internal_account": True}, "internal"),
        ({"sales_team": False}, "Sales Team"),
        ({"client_id": "ACME___NOCONTACT"}, "cannot be reached"),
    ):
        s = approved_scope(client(**over), approval(), cycle_start=CYCLE, multibranch=False)
        assert s["approved"] is False and s["invoices"] == [] and word in s["reason"]


def test_multibranch_ids_count_distinct_branches_of_the_parent():
    many = [client(f"P___c{i}@x.ph", parent_name="P", branch_customer_ids=[f"b{i}"]) for i in range(5)]
    few = [client("Q___a@x.ph", parent_name="Q", branch_customer_ids=["b1", "b2"])]
    assert multibranch_client_ids(many + few) == {c["client_id"] for c in many}
