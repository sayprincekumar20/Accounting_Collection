"""End to end, every channel: provider event -> receiver -> client match -> agent (scripted) -> sender (fake provider)
-> stored conversation -> the rows the Messages page reads. Nothing real is contacted."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.agent import inbound
from app.agent.service import handle_inbound
from app.domain.cycle import manila_today
from app.intake.gmail import run_intake
from app.intake.threads import inbound_args, make_thread_lookup
from app.models import Escalation
from app.senders.dispatch import dispatch
from app.senders.gmail_mark_read import mark_as_read
from app.services import context as svc
from tests.fakes_agent import FakeZoho, ScriptedModel
from tests.test_auto_reply import Http, settings
from tests.test_context_api import CID, fake_client
from tests.test_email_rules import Gmail, raw
from tests.test_webhooks import H, sign, sms, vapi

CLIENT = {**fake_client(), "phone": "09171234567", "email": "owner@acme.ph"}
REPLY = [("", [("submit_reply", {"reply_text": "Thanks, noted.", "summary": "ack"})])]


def rows(client, table="conversations"):
    return client.get(f"/v1/compat/tables/{table}", headers={"X-API-Key": "test-key"}).json()["rows"]


def run_parsed(db, parsed, http, *, unlocked=True, script=REPLY):
    st = settings(outbound_enabled=unlocked)
    return inbound.process_inbound(
        db, model=ScriptedModel(script=script), zoho=FakeZoho(), clients=[CLIENT], parsed=parsed,
        send=lambda ch, to, text: dispatch(ch, to, text, settings=st, http=http),
    )  # fmt: skip


@pytest.mark.parametrize("channel,phone_id", [("sms", "PHS"), ("viber", "PHV")])
def test_sms_and_viber_event_to_provider_reply_and_messages_page(hooks, db, channel, phone_id):
    hooks.post("/v1/webhooks/sms", json=sms(phone_id=phone_id, id="e2e1"))
    parsed = hooks.seen[0]
    http = Http()
    out = run_parsed(db, parsed, http)
    assert out["result"] == "drafted" and out["status"] == "sent"
    url, kw = http.calls[-1]  # a viber reply first puts the number in the AR group
    assert url.endswith("/messages/send") and kw["json"]["content"] == "Thanks, noted."
    page = rows(hooks)
    assert {(r["direction"], r["channel"]) for r in page} == {
        ("INBOUND", channel.upper()),
        ("OUTBOUND", channel.upper()),
    }
    assert {r["client_name"] for r in page} == {"ACME"}


def test_whatsapp_event_to_provider_reply(hooks, db):
    form = {"From": "whatsapp:+639171234567", "Body": "hello", "MessageSid": "SM9", "NumMedia": "0"}
    sig = sign("https://core.example/v1/webhooks/whatsapp", form)
    hooks.post("/v1/webhooks/whatsapp", data=form, headers={"X-Twilio-Signature": sig})
    http = Http()
    assert run_parsed(db, hooks.seen[0], http)["status"] == "sent"
    url, kw = http.calls[0]
    assert url.endswith("/Messages.json") and kw["data"]["Body"] == "Thanks, noted."
    assert {r["channel"] for r in rows(hooks)} == {"WHATSAPP"}


def test_email_reply_on_a_reminder_thread_is_sent_marked_read_and_shown(hooks, db):
    svc.add_message(db, actor="t", client_id=CID, data={"channel": "email", "direction": "out", "body": "reminder",
                    "external_id": "r1", "thread_id": "T1", "source": "reminder"})  # fmt: skip
    http, marked, st = Http(), [], settings()
    model = ScriptedModel(script=REPLY)

    def handle(client, msg):
        return handle_inbound(db, model=model, zoho=FakeZoho(), client=client, channel="email", actor="intake",
                              send=lambda ch, to, text: dispatch(ch, to, text, settings=st, http=http),
                              **inbound_args(client, msg))  # fmt: skip

    out = run_intake(
        Gmail(raw("m1", "owner@acme.ph", "We pay friday")), clients=[CLIENT], own_address="grace@rareglobalfood.com",
        thread_lookup=make_thread_lookup(db), handle=handle,
        mark_read=lambda mid: marked.append(mid) or mark_as_read(st, mid, http=http),
    )  # fmt: skip
    assert out["answered"] == 1 and out["marked_read"] == 1 and marked == ["m1"]
    assert any(u.endswith("/messages/send") for u, _ in http.calls)
    assert any(u.endswith("/messages/m1/modify") for u, _ in http.calls)
    assert {r["channel"] for r in rows(hooks)} == {"EMAIL"}


def test_a_plain_email_not_on_a_reminder_thread_is_stored_but_left_for_the_ar_team(hooks, db):
    http, marked = Http(), []
    st = settings()
    model = ScriptedModel(script=REPLY)

    def handle(client, msg):
        return handle_inbound(db, model=model, zoho=FakeZoho(), client=client, channel="email", actor="intake",
                              send=lambda ch, to, text: dispatch(ch, to, text, settings=st, http=http),
                              **inbound_args(client, msg))  # fmt: skip

    out = run_intake(Gmail(raw("m2", "owner@acme.ph", "hello there")), clients=[CLIENT],
                     own_address="grace@rareglobalfood.com", thread_lookup=make_thread_lookup(db), handle=handle,
                     mark_read=marked.append)  # fmt: skip
    assert http.calls == [] and marked == [] and out["marked_read"] == 0
    assert [r["direction"] for r in rows(hooks)] == ["INBOUND"]


def test_while_locked_nothing_is_sent_and_the_message_is_still_visible(hooks, db):
    hooks.post("/v1/webhooks/sms", json=sms(id="e2e2"))
    http = Http()
    out = run_parsed(db, hooks.seen[0], http, unlocked=False)
    assert out["status"] == "draft" and http.calls == []
    assert [r["direction"] for r in rows(hooks)] == ["INBOUND"]


def test_an_escalation_reaches_the_dashboard_and_stops_further_automatic_replies(hooks, db):
    script = [("", [("notify_ar_team", {"reason": "wants a statement", "summary": "asked"})]),
              ("", [("submit_reply", {"reply_text": "Our team will follow up.", "summary": "x"})])]  # fmt: skip
    hooks.post("/v1/webhooks/sms", json=sms(id="e2e3"))
    http = Http()
    run_parsed(db, hooks.seen[0], http, script=script)
    esc = rows(hooks, "escalations")
    assert [(e["reason"], e["status"], e["client_name"]) for e in esc] == [
        ("wants a statement", "OPEN", "ACME")
    ]
    n = len(http.calls)
    hooks.post("/v1/webhooks/sms", json=sms(id="e2e4", content="hello??"))
    out = run_parsed(db, hooks.seen[1], http)
    assert out["status"] == "suppressed" and len(http.calls) == n  # a person has it now
    assert db.scalar(select(func.count()).select_from(Escalation)) == 1


def test_a_voice_promise_appears_in_the_promise_history(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=3)).isoformat()
    hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi({"promise_date": day}), headers=H)
    p = rows(hooks, "promise_history")
    assert [(r["promise_date"], r["channel"], r["client_name"]) for r in p] == [(day, "VOICE", "ACME")]
