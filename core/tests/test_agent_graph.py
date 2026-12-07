from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.agent.graph import run_agent
from app.models import ClientFlag, Escalation, Promise
from tests.fakes_agent import FakeZoho, ScriptedModel

CID = "ACME___a@x.ph"


def client():
    return {
        "client_id": CID, "client_name": "ACME", "internal_account": False, "sales_team": True,
        "branches": [{"branch_name": "ACME", "details": [
            {"invoice_number": "1001", "balance": 100, "due_date": "2026-11-01", "status": "OVERDUE"},
            {"invoice_number": "1002", "balance": 50, "due_date": "2026-11-10", "status": "OVERDUE"},
        ]}],
    }  # fmt: skip


def submit(text="Thanks, noted.", summary="s"):
    return ("", [("submit_reply", {"reply_text": text, "summary": summary})])


def go(db, script, zoho=None, msg="hello", channel="email"):
    model = ScriptedModel(script=script)
    return run_agent(
        db, model=model, client=client(), channel=channel, message=msg, zoho=zoho or FakeZoho()
    ), model


def future(days=3):
    return (datetime.now(UTC) + timedelta(days=days)).date().isoformat()


def test_promise_flows_through_tools_and_sets_flag(db):
    res, _ = go(
        db,
        [
            ("", [("record_payment_promise", {"promise_date": future(), "reason": "payment_promise"})]),
            submit("Thank you, we noted your date."),
        ],
    )
    assert res["promise_recorded"] is True and res["reply_text"].startswith("Thank you")
    assert db.scalar(select(func.count()).select_from(Promise)) == 1


def test_model_cannot_claim_a_promise_that_failed(db):
    res, _ = go(
        db,
        [
            ("", [("record_payment_promise", {"promise_date": "2020-01-01", "reason": "payment_promise"})]),
            submit("Done, paused."),
        ],
    )
    assert res["promise_recorded"] is False
    assert db.scalar(select(func.count()).select_from(Promise)) == 0


def test_escalation_is_stored_and_flag_set(db):
    res, _ = go(db, [("", [("notify_ar_team", {"reason": "dispute", "summary": "five sections"})]), submit()])
    assert res["notified_ar"] is True
    assert db.scalar(select(func.count()).select_from(Escalation)) == 1


def test_flag_account_writes_a_note(db):
    go(db, [("", [("flag_account", {"flag_note": "WRONG_RECIPIENT: x"})]), submit()])
    assert db.scalar(select(ClientFlag.note)).startswith("WRONG_RECIPIENT")


def test_other_customers_invoice_is_not_disclosed(db):
    z = FakeZoho(
        {"invoices": {"invoices": [{"invoice_number": "999", "customer_name": "OTHER CO", "balance": 5}]}}
    )
    go(db, [("", [("check_invoice_by_number", {"invoice_number": "999"})]), submit()], zoho=z)
    # second model call received the tool result: it must not contain the other customer's data
    res, model = go(db, [("", [("check_invoice_by_number", {"invoice_number": "999"})]), submit()], zoho=z)
    tool_msgs = [m.content for m in model.seen[-1] if getattr(m, "type", "") == "tool"]
    assert tool_msgs and "OTHER CO" not in tool_msgs[0] and "different customer" in tool_msgs[0]


def test_zoho_failure_is_reported_to_the_model_not_raised(db):
    res, model = go(
        db,
        [("", [("check_invoice_by_number", {"invoice_number": "1001"})]), submit()],
        zoho=FakeZoho(fail=True),
    )
    assert res["reply_text"] and any(c["ok"] is False for c in res["tool_log"])


def test_unapproved_invoice_in_reply_becomes_holding_reply(db):
    res, _ = go(db, [submit("Invoice 1002 is overdue, please pay.")])
    assert "1002" not in res["reply_text"] and res["guard_notes"]


def test_handoff_runs_tools_but_suppresses_reply(db):
    db.add(
        Escalation(
            ref="r1",
            client_id=CID,
            company_key="acme",
            client_name="ACME",
            channel="email",
            reason="x",
            summary="",
            status="open",
            assigned_to="",
        )
    )
    db.commit()
    res, _ = go(
        db,
        [
            ("", [("record_payment_promise", {"promise_date": future(), "reason": "payment_promise"})]),
            submit("ok"),
        ],
    )
    assert res["suppressed"] is True and res["reply_text"] == "ok" and res["promise_recorded"] is True


def test_plain_text_answer_gives_holding_reply_and_note(db):
    res, _ = go(db, [("just text, no tool", [])])
    assert "follow up" in res["reply_text"] and any("did not submit" in n for n in res["guard_notes"])


def test_step_limit_stops_a_looping_agent(db):
    res, model = go(db, [("", [("check_credit_notes", {})])])
    assert model.cursor <= 8 and any("did not submit" in n for n in res["guard_notes"])


def test_unknown_tool_and_bad_arguments_do_not_crash(db):
    res, _ = go(db, [("", [("nope", {}), ("record_payment_promise", {"promise_date": 5})]), submit()])
    assert res["reply_text"] and any(c["ok"] is False for c in res["tool_log"])


def test_agent_receives_the_playbook_and_override_rules(db):
    _, model = go(db, [submit()])
    system = model.seen[0][0].content
    assert "BACKEND OVERRIDES" in system and "scope.invoices" in system and "Cliq" not in system
    assert "ALWAYS recorded" in system and "NEVER tell the client anything about approvals" in system


def test_a_closed_business_is_promised_and_escalated_with_what_the_client_said(db):
    res, _ = go(
        db,
        [
            (
                "",
                [
                    (
                        "record_payment_promise",
                        {"promise_date": future(), "reason": "business_closed_pending_review"},
                    )
                ],
            ),
            submit(),
        ],
    )
    e = db.scalar(select(Escalation))
    assert res["promise_recorded"] is True and e is not None and "closed" in e.reason.lower()
    assert db.scalar(select(func.count()).select_from(Promise)) == 1
