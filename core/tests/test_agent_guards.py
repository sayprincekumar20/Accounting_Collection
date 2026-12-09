from datetime import UTC, datetime, timedelta

from app.agent.guards import HOLDING, finalize, handoff_active, out_of_scope_invoices, sanitize_reply

SCOPE = {"invoices": [{"invoice_number": "1001"}]}


def test_sanitize_removes_dashes_links_and_missing_lines():
    out = sanitize_reply("Hello — see https://pay.me now\nPO not on file\nInvoice 1001: 500", "email")
    assert "—" not in out and "http" not in out and "PO not on file" not in out and "1001" in out


def test_sanitize_cuts_to_the_channel_limit():
    assert len(sanitize_reply("x" * 400, "sms")) == 150


def test_unapproved_invoice_in_reply_is_found_but_approved_one_is_not():
    assert out_of_scope_invoices("Invoice 1002 is overdue", SCOPE, ["1001", "1002"]) == ["1002"]
    assert out_of_scope_invoices("Invoice 1001 is overdue", SCOPE, ["1001", "1002"]) == []
    assert out_of_scope_invoices("Invoice 10019 xx", SCOPE, ["1001", "1002"]) == []


def test_flags_come_from_real_tool_calls_only():
    r = finalize(
        reply="ok",
        channel="email",
        scope=SCOPE,
        all_invoice_numbers=[],
        handoff=False,
        tool_calls=[{"name": "notify_ar_team", "ok": False}, {"name": "record_payment_promise", "ok": True}],
    )
    assert r["notified_ar"] is False and r["promise_recorded"] is True


def test_out_of_scope_reply_becomes_holding_reply():
    r = finalize(
        reply="Invoice 1002 is overdue",
        channel="email",
        scope=SCOPE,
        all_invoice_numbers=["1001", "1002"],
        handoff=False,
        tool_calls=[],
    )
    assert r["reply_text"] == HOLDING and r["guard_notes"]


def test_handoff_suppresses_the_reply():
    r = finalize(
        reply="hi", channel="email", scope=SCOPE, all_invoice_numbers=[], handoff=True, tool_calls=[]
    )
    assert r["suppressed"] is True and r["reply_text"] == "hi"


def test_empty_reply_is_suppressed():
    assert finalize(
        reply="  ", channel="email", scope=SCOPE, all_invoice_numbers=[], handoff=False, tool_calls=[]
    )["suppressed"]


def test_handoff_lasts_the_whole_cycle_even_after_ar_marks_the_case_resolved():
    now = datetime(2026, 12, 4, tzinfo=UTC)
    recent = now - timedelta(hours=2)
    old = now - timedelta(days=20)
    assert handoff_active([{"status": "open", "created_at": recent}], now)
    assert handoff_active([{"status": "resolved", "created_at": recent}], now)
    assert handoff_active([{"status": "in_progress", "created_at": recent}], now)
    assert not handoff_active([{"status": "open", "created_at": old}], now)
    assert not handoff_active([{"status": "resolved", "created_at": old}], now)


def test_internal_approval_wording_never_reaches_the_client():
    for leak in (
        "This account isn't approved for collections this cycle.",
        "Only approved invoices are in scope.",
    ):
        r = finalize(
            reply=leak, channel="email", scope=SCOPE, all_invoice_numbers=[], handoff=False, tool_calls=[]
        )
        assert r["reply_text"] == HOLDING and r["guard_notes"]


def test_normal_wording_passes():
    r = finalize(
        reply="Thanks, we noted your payment on Friday.",
        channel="email",
        scope=SCOPE,
        all_invoice_numbers=[],
        handoff=False,
        tool_calls=[],
    )
    assert r["reply_text"].startswith("Thanks") and not r["guard_notes"]
