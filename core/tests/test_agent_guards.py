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


def test_a_sentence_that_says_something_is_not_on_file_is_removed_but_the_rest_of_the_reply_stays():
    out = sanitize_reply("The PO number is not on file. Our team will check and follow up.", "sms")
    assert "not on file" not in out and "Our team will check and follow up." in out


def test_a_reply_that_is_only_a_not_on_file_line_becomes_the_holding_reply_instead_of_silence():
    r = finalize(
        reply="The PO number is not on file for that invoice.", channel="sms", scope=SCOPE,
        all_invoice_numbers=[], handoff=False, tool_calls=[],
    )  # fmt: skip
    assert r["reply_text"] == HOLDING and r["suppressed"] is False
    assert any("holding reply" in n for n in r["guard_notes"])


def test_a_holding_reply_is_still_held_back_while_ar_has_the_client():
    r = finalize(
        reply="The PO number is not on file.", channel="whatsapp", scope=SCOPE,
        all_invoice_numbers=[], handoff=True, tool_calls=[],
    )  # fmt: skip
    assert r["suppressed"] is True


def test_the_ai_reply_agent_answers_again_once_ar_resolves_the_case():
    now = datetime(2026, 12, 4, tzinfo=UTC)
    recent = now - timedelta(hours=2)
    old = now - timedelta(days=20)
    assert handoff_active([{"status": "open", "created_at": recent}], now)
    assert not handoff_active([{"status": "resolved", "created_at": recent}], now)
    assert handoff_active([{"status": "waiting_customer", "created_at": recent}], now)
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


def test_a_sentence_about_an_internal_lookup_failure_is_removed_and_the_rest_kept():
    reply = ("Thanks for letting us know. I tried to pull up payments for invoice 34556 but our payment lookup failed. "
             "I've asked our accounts team to verify your bank transfer. Could you send the transfer date and reference?")  # fmt: skip
    r = finalize(
        reply=reply, channel="email", scope=SCOPE, all_invoice_numbers=[], handoff=False, tool_calls=[]
    )
    assert "fail" not in r["reply_text"].lower()
    assert r["reply_text"].startswith("Thanks for letting us know.")
    assert "Could you send the transfer date and reference?" in r["reply_text"]
    assert any("internal failure" in n for n in r["guard_notes"])


def test_normal_replies_are_untouched_by_the_failure_rule():
    reply = "Thanks, noted. Your payment on Friday is recorded."
    r = finalize(
        reply=reply, channel="email", scope=SCOPE, all_invoice_numbers=[], handoff=False, tool_calls=[]
    )
    assert r["reply_text"] == reply and r["guard_notes"] == []
