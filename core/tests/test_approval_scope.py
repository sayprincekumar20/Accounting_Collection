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


def test_multibranch_ids_count_distinct_branches_billed_to_the_parent():
    many = [
        client(f"P___c{i}@x.ph", parent_name="P", branch_customer_ids=[f"b{i}"], bill_to_parent_ids=[f"b{i}"])
        for i in range(5)
    ]
    few = [client("Q___a@x.ph", parent_name="Q", branch_customer_ids=["b1", "b2"])]
    assert multibranch_client_ids(many + few) == {c["client_id"] for c in many}


def past(approved=True, days_ago=7, excluded=(), invoices=None, by="Prince"):
    return {
        "cycle_start": CYCLE - timedelta(days=days_ago),
        "approved": approved,
        "approved_by": by,
        "approved_at": CYCLE - timedelta(days=days_ago) + timedelta(hours=3),
        "excluded_invoices": list(excluded),
        "invoices": invoices
        if invoices is not None
        else [
            {"invoice_number": "1", "balance": 120, "status": "OVERDUE"},
            {"invoice_number": "2", "balance": 50, "status": "OVERDUE"},
        ],
    }


def test_without_this_weeks_approval_a_reply_may_use_last_weeks_approved_data_flagged_as_earlier():
    s = approved_scope(client(), None, cycle_start=CYCLE, multibranch=False, history=[past(excluded=["2"])])
    assert s["automation_allowed"] is False  # reminders, texts and calls still need this week's approval
    ctx = s["reply_context"]
    assert ctx["source"] == "earlier_cycle" and ctx["stale"] is True
    assert [i["invoice_number"] for i in ctx["invoices"]] == ["1"] and ctx["invoices"][0]["balance"] == 120
    assert "check the current balance" in ctx["note"]


def test_with_this_weeks_approval_the_reply_uses_this_weeks_invoices():
    s = approved_scope(client(), approval(), cycle_start=CYCLE, multibranch=False, history=[past()])
    assert s["automation_allowed"] is True and s["reply_context"]["source"] == "this_cycle"


def test_a_removal_this_week_hands_the_client_to_the_ar_team():
    removed = past(approved=False, days_ago=0)
    removed["approved_at"] = CYCLE + timedelta(hours=2)
    s = approved_scope(client(), None, cycle_start=CYCLE, multibranch=False, history=[removed, past()])
    assert s["reply_context"]["source"] == "none" and "removed" in s["reply_context"]["reason"]


def test_no_history_and_blocked_clients_have_no_reply_context():
    assert (
        approved_scope(client(), None, cycle_start=CYCLE, multibranch=False, history=[])["reply_context"][
            "source"
        ]
        == "none"
    )
    blocked = approved_scope(
        client(internal_account=True), None, cycle_start=CYCLE, multibranch=False, history=[past()]
    )
    assert blocked["reply_context"]["source"] == "none"


def test_an_employee_account_is_blocked_like_an_internal_one():
    from app.domain.approval_scope import _blocked

    assert "employee" in _blocked({"client_id": "A___x", "employee_account": True})
    assert _blocked({"client_id": "A___x", "employee_account": False}) == ""


def test_an_unlocked_5_plus_account_keeps_the_channels_accounting_chose():
    plan = {"1": {"pdf": True, "text": True, "call": False}}
    s = approved_scope(
        client(), approval(invoice_plan=plan, allow_multibranch=True), cycle_start=CYCLE, multibranch=True
    )
    assert not s["pdf_only"] and s["invoices"][0]["channels"] == {"pdf": True, "text": True, "call": False}


def test_the_unlock_does_nothing_without_this_cycles_approval():
    old = approval(
        approved_at=CYCLE - timedelta(days=3), allow_multibranch=True
    )  # the Friday before: last week
    s = approved_scope(client(), old, cycle_start=CYCLE, multibranch=True)
    assert s["pdf_only"] and s["invoices"] == []
