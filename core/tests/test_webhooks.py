import base64
import hashlib
import hmac
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.api import webhooks
from app.config import get_settings
from app.domain.cycle import manila_today
from app.models import ClientFlag, ClientMessage, Escalation, Promise

CID = "ACME___a@x.ph"


def sms(**over):
    return {"event": "incoming_message", "secret": "s1", "phone_id": "PHS", "from_number": "+639171234567",
            "content": "will pay friday", "id": "m1", **over}  # fmt: skip


def test_sms_wrong_secret_is_403_and_nothing_runs(hooks):
    assert hooks.post("/v1/webhooks/sms", json=sms(secret="bad")).status_code == 403
    assert hooks.seen == []


def test_sms_is_acked_at_once_and_queued_as_sms(hooks):
    r = hooks.post("/v1/webhooks/sms", json=sms())
    assert r.status_code == 200 and r.json() == {"messages": []}
    assert [(p["channel"], p["message_id"]) for p in hooks.seen] == [("sms", "m1")]


def test_viber_is_told_apart_by_its_route(hooks):
    hooks.post("/v1/webhooks/sms", json=sms(phone_id="PHV", id="m2", secret="s2"))
    assert hooks.seen[0]["channel"] == "viber"


def test_own_number_and_other_events_are_ignored(hooks):
    assert hooks.post("/v1/webhooks/sms", json=sms(from_number="09170000000")).status_code == 200
    assert hooks.post("/v1/webhooks/sms", json=sms(event="send_status")).status_code == 200
    assert hooks.seen == []


def sign(url, form, token="wa-token"):
    data = url + "".join(f"{k}{form[k]}" for k in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def test_whatsapp_needs_a_valid_signature(hooks):
    form = {"From": "whatsapp:+639171234567", "Body": "hello", "MessageSid": "SM1", "NumMedia": "0"}
    assert hooks.post("/v1/webhooks/whatsapp", data=form).status_code == 403
    bad = hooks.post("/v1/webhooks/whatsapp", data=form, headers={"X-Twilio-Signature": "nope"})
    assert bad.status_code == 403 and hooks.seen == []


def test_whatsapp_valid_signature_queues_and_returns_empty_twiml(hooks):
    form = {"From": "whatsapp:+639171234567", "Body": "hello", "MessageSid": "SM1", "NumMedia": "0"}
    sig = sign("https://core.example/v1/webhooks/whatsapp", form)
    r = hooks.post("/v1/webhooks/whatsapp", data=form, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 200 and r.text == "<Response/>"
    assert hooks.seen[0]["channel"] == "whatsapp"


def vapi(args, tid="t1", **vars_):
    return {"message": {"toolCallList": [{"id": tid, "function": {"name": "x", "arguments": args}}],
                        "call": {"assistantOverrides": {"variableValues": {"client_id": CID, "client_name": "ACME", **vars_}}}}}  # fmt: skip


H = {"x-vapi-secret": "vs"}


def test_voice_endpoints_reject_a_wrong_secret(hooks):
    for path in ("record-promise", "notify-ar", "flag-account"):
        assert hooks.post(f"/v1/webhooks/voice/tool/{path}", json=vapi({})).status_code == 403
    assert hooks.post("/v1/webhooks/voice/end-of-call", json={}).status_code == 403


def test_voice_promise_inside_the_window_is_saved(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=3)).isoformat()
    r = hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi({"promise_date": day}), headers=H)
    res = r.json()["results"][0]
    assert res["toolCallId"] == "t1" and res["result"].startswith("SAVED")
    p = db.scalar(select(Promise).where(Promise.client_id == CID))
    assert p.promise_date.isoformat() == day and p.channel == "voice"


@pytest.mark.parametrize("delta", [-1, 11])
def test_voice_promise_outside_the_window_is_not_saved(hooks, db, delta):
    day = (date.fromisoformat(manila_today()) + timedelta(days=delta)).isoformat()
    r = hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi({"promise_date": day}), headers=H)
    assert not r.json()["results"][0]["result"].startswith("SAVED")
    assert db.scalar(select(func.count()).select_from(Promise)) == 0


def test_voice_promise_accepts_arguments_sent_as_a_json_string(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=2)).isoformat()
    hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi(f'{{"promise_date": "{day}"}}'), headers=H)
    assert db.scalar(select(func.count()).select_from(Promise)) == 1


def test_voice_notify_and_flag_write_our_own_tables(hooks, db):
    n = hooks.post("/v1/webhooks/voice/tool/notify-ar", json=vapi({"reason": "wants a statement"}), headers=H)
    assert "notified" in n.json()["results"][0]["result"]
    hooks.post("/v1/webhooks/voice/tool/flag-account", json=vapi({"flag_note": "wrong person"}), headers=H)
    assert db.scalar(select(Escalation.reason).where(Escalation.client_id == CID)) == "wants a statement"
    assert db.scalar(select(ClientFlag.note).where(ClientFlag.client_id == CID)) == "wrong person"


def report(transcript="", **over):
    return {"message": {"type": "end-of-call-report", "transcript": transcript, "summary": "Call summary",
                        "endedReason": "hangup", "startedAt": "2026-12-04T01:00:00Z",
                        "call": {"id": "c1", "assistantOverrides": {"variableValues": {"client_id": CID, "client_name": "ACME"}}},
                        **over}}  # fmt: skip


def test_end_of_call_stores_the_call_and_is_idempotent(hooks, db):
    for _ in range(2):
        r = hooks.post("/v1/webhooks/voice/end-of-call", json=report(), headers=H)
        assert r.status_code == 200 and r.json()["result"] == "logged"
    assert (
        db.scalar(select(func.count()).select_from(ClientMessage).where(ClientMessage.channel == "voice"))
        == 1
    )


def test_end_of_call_without_a_client_or_of_another_type_is_ignored(hooks, db):
    assert (
        hooks.post(
            "/v1/webhooks/voice/end-of-call", json={"message": {"type": "status-update"}}, headers=H
        ).json()["result"]
        == "ignored"
    )
    no_client = report()
    no_client["message"]["call"]["assistantOverrides"] = {}
    assert (
        hooks.post("/v1/webhooks/voice/end-of-call", json=no_client, headers=H).json()["result"] == "ignored"
    )
    assert db.scalar(select(func.count()).select_from(ClientMessage)) == 0


def test_end_of_call_safety_net_raises_an_escalation_only_when_the_classifier_says_so(hooks, db):
    from tests.fakes_agent import ScriptedModel  # noqa: F401  (a plain stub is enough here)

    class Stub:
        def __init__(self, text):
            self.text = text

        def invoke(self, _):
            return type("M", (), {"content": self.text})()

    talk = "AI: hello\nUser: please send me the statement of account, I need a copy " + "x" * 150
    hooks.app.dependency_overrides[webhooks.get_voice_model] = lambda: Stub(
        '{"needs_ar": true, "summary": "Wants a statement"}'
    )
    r = hooks.post("/v1/webhooks/voice/end-of-call", json=report(talk), headers=H)
    assert r.json()["safety_escalation"] is True
    assert "Wants a statement" in db.scalar(select(Escalation.reason).where(Escalation.client_id == CID))
    hooks.app.dependency_overrides[webhooks.get_voice_model] = lambda: Stub("not json")
    db.execute(Escalation.__table__.delete())
    db.commit()
    r2 = hooks.post(
        "/v1/webhooks/voice/end-of-call",
        json=report(talk, call={"id": "c2", "assistantOverrides": {"variableValues": {"client_id": CID}}}),
        headers=H,
    )
    assert r2.json()["safety_escalation"] is False


def test_inbound_modules_never_reach_an_outbound_provider():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app"
    text = "".join(
        (root / f).read_text(encoding="utf-8")
        for f in ("api/webhooks.py", "agent/voice.py", "agent/inbound.py", "intake/channels.py")
    )
    assert not re.search(
        r"httpx|requests\.|api\.twilio|api\.telerivet|api\.vapi|smtplib|ensure_allowed", text
    )


def test_whatsapp_token_can_come_from_the_twilio_auth_token_name(monkeypatch):
    monkeypatch.delenv("WHATSAPP_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "same-token")
    get_settings.cache_clear()
    try:
        assert get_settings().whatsapp_auth_token == "same-token"
    finally:
        get_settings.cache_clear()


class Resp:
    def __init__(self, status=200, content=b"", headers=None):
        self.status_code, self.content, self.headers = status, content, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeHttp:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, auth=None):
        self.calls.append((url, auth))
        return self.responses.pop(0)


class SeeModel:
    def invoke(self, messages):
        return type("M", (), {"content": "Amount 5,000 on 2026-12-03, ref 99123, BDO"})()


def test_media_only_fetches_twilio_https_addresses():
    from app.intake.media import media_url_ok

    assert media_url_ok("https://api.twilio.com/2010-04-01/Accounts/AC1/Messages/MM1/Media/ME1")
    for bad in (
        "http://api.twilio.com/x",
        "https://evil.com/x",
        "https://twilio.com.evil.com/x",
        "file:///etc/passwd",
    ):
        assert not media_url_ok(bad)


def test_image_is_read_and_marked_unverified():
    from app.intake.media import read_attachment

    http = FakeHttp(Resp(200, b"img", {"content-type": "image/jpeg"}))
    out = read_attachment(
        "https://api.twilio.com/m/1", account_sid="AC1", auth_token="t", model=SeeModel(), http=http
    )
    assert "5,000" in out and "NOT verified" in out
    assert http.calls[0][1] == ("AC1", "t")


def test_redirect_to_signed_storage_is_followed_without_credentials():
    from app.intake.media import read_attachment

    http = FakeHttp(Resp(307, headers={"location": "https://media.twiliocdn.com/signed"}),
                    Resp(200, b"img", {"content-type": "image/png"}))  # fmt: skip
    read_attachment(
        "https://api.twilio.com/m/1", account_sid="AC1", auth_token="t", model=SeeModel(), http=http
    )
    assert http.calls[1] == ("https://media.twiliocdn.com/signed", None)


def test_unreadable_or_foreign_attachments_never_raise():
    from app.intake.media import read_attachment

    for url, http in (
        ("https://evil.com/x", FakeHttp()),
        ("https://api.twilio.com/m/1", FakeHttp(Resp(500))),
        ("https://api.twilio.com/m/1", FakeHttp(Resp(200, b"x", {"content-type": "application/zip"}))),
        ("https://api.twilio.com/m/1", FakeHttp(Resp(200, b"x" * 8_000_001, {"content-type": "image/png"}))),
    ):
        out = read_attachment(url, account_sid="a", auth_token="t", model=SeeModel(), http=http)
        assert out.startswith("[The client sent a file") and "AR team" in out


def test_attachment_text_is_added_to_the_message_the_agent_sees(db, monkeypatch):
    from app.agent import inbound

    seen = {}
    monkeypatch.setattr(
        inbound,
        "handle_inbound",
        lambda *a, **k: (seen.update(k) or type("D", (), {"id": 1, "status": "draft"})(), False),
    )
    clients = [{"client_id": CID, "phone": "09171234567"}]
    parsed = {"channel": "whatsapp", "phone": "639171234567", "text": "[The client sent an attachment]", "message_id": "SM9",
              "attachment_url": "https://api.twilio.com/m/1"}  # fmt: skip
    inbound.process_inbound(
        db, model=None, zoho=None, clients=clients, parsed=parsed, read_media=lambda u: "[read: slip]"
    )
    assert seen["message"] == "[read: slip]"
    parsed2 = {**parsed, "text": "here is the slip", "message_id": "SM10"}
    inbound.process_inbound(
        db, model=None, zoho=None, clients=clients, parsed=parsed2, read_media=lambda u: "[read: slip]"
    )
    assert seen["message"] == "here is the slip\n[read: slip]"


class Reply:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class TeleHttp:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def get(self, url, params=None, auth=None):
        self.calls.append((url, params, auth))
        return self.replies.pop(0)


def test_viber_contact_in_the_accounting_group_is_ours():
    from app.intake.telerivet import TelerivetReader

    http = TeleHttp(Reply({"group_ids": ["CGx", "CGar"]}))
    r = TelerivetReader("key", "PJ1", http)
    assert r.in_group("CGar", contact_id="C1") is True
    assert http.calls[0][0].endswith("/projects/PJ1/contacts/C1") and http.calls[0][2] == ("key", "")


def test_viber_contact_outside_the_group_or_unknown_or_failing_is_not_ours():
    from app.intake.telerivet import TelerivetReader

    assert (
        TelerivetReader("k", "P", TeleHttp(Reply({"group_ids": ["CGother"]}))).in_group(
            "CGar", contact_id="C1"
        )
        is False
    )
    assert (
        TelerivetReader("k", "P", TeleHttp(Reply({"data": []}))).in_group("CGar", phone="639171234567")
        is False
    )
    assert TelerivetReader("k", "P", TeleHttp(Reply({}, 500))).in_group("CGar", contact_id="C1") is False


def test_lookup_by_phone_when_the_event_has_no_contact_id():
    from app.intake.telerivet import TelerivetReader

    http = TeleHttp(Reply({"data": [{"group_ids": ["CGar"]}]}))
    assert TelerivetReader("k", "P", http).in_group("CGar", phone="639171234567") is True
    assert http.calls[0][1]["phone_number"] == "+639171234567"


def test_only_viber_goes_through_the_group_check(monkeypatch):
    from app.config import Settings

    s = Settings(telerivet_api_key="", _env_file=None)
    assert webhooks.viber_allowed(s, {"channel": "sms", "phone": "63917"}) is True
    assert webhooks.viber_allowed(s, {"channel": "whatsapp", "phone": "63917"}) is True
    assert webhooks.viber_allowed(s, {"channel": "viber", "phone": "63917"}) is False  # no key: fail closed

    class Reader:
        def in_group(self, gid, **k):
            return k["contact_id"] == "C1"

    s2 = Settings(telerivet_api_key="k", ar_viber_group_id="CGar", _env_file=None)
    assert (
        webhooks.viber_allowed(s2, {"channel": "viber", "phone": "63917", "contact_id": "C1"}, Reader())
        is True
    )
    assert (
        webhooks.viber_allowed(s2, {"channel": "viber", "phone": "63917", "contact_id": "C2"}, Reader())
        is False
    )


def test_process_inbound_skips_a_conversation_the_gate_refuses(db):
    from app.agent import inbound

    clients = [{"client_id": CID, "phone": "09171234567"}]
    parsed = {"channel": "viber", "phone": "639171234567", "text": "hi", "message_id": "V1"}
    out = inbound.process_inbound(
        db, model=None, zoho=None, clients=clients, parsed=parsed, allow=lambda p: False
    )
    assert out["result"] == "ignored"
    assert db.scalar(select(func.count()).select_from(ClientMessage)) == 0


def test_voice_notify_shows_grace_s_summary_as_the_reason_when_no_reason_is_sent(hooks, db):
    s = "Customer says the PO is wrong and wants a corrected invoice for 10001."
    hooks.post("/v1/webhooks/voice/tool/notify-ar", json=vapi({"summary": s}), headers=H)
    e = db.scalar(select(Escalation).where(Escalation.client_id == CID))
    assert e.reason == s and e.summary == s


def test_business_closed_is_kept_for_30_days_stored_and_escalated(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=25)).isoformat()
    args = {"promise_date": day, "reason": "business_closed_pending_review"}
    r = hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi(args), headers=H)
    assert r.json()["results"][0]["result"].startswith("SAVED")
    assert (
        db.scalar(select(Promise.reason).where(Promise.client_id == CID)) == "business_closed_pending_review"
    )
    e = db.scalar(select(Escalation).where(Escalation.client_id == CID))
    assert "closed" in e.reason.lower() and day in e.summary and e.channel == "voice"


def test_business_closed_further_than_30_days_is_not_saved(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=31)).isoformat()
    args = {"promise_date": day, "reason": "business_closed_pending_review"}
    r = hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi(args), headers=H)
    assert not r.json()["results"][0]["result"].startswith("SAVED")


def test_closed_promise_and_notify_in_one_call_make_one_escalation_with_both_details(hooks, db):
    day = (date.fromisoformat(manila_today()) + timedelta(days=20)).isoformat()
    args = {"promise_date": day, "reason": "business_closed_pending_review"}
    hooks.post("/v1/webhooks/voice/tool/record-promise", json=vapi(args), headers=H)
    hooks.post(
        "/v1/webhooks/voice/tool/notify-ar",
        json=vapi({"summary": "Owner abroad; reopens in January."}),
        headers=H,
    )
    (e,) = db.scalars(select(Escalation).where(Escalation.client_id == CID)).all()
    assert day in e.summary and "reopens in January" in e.summary


def test_a_flag_saying_the_business_is_closed_also_escalates(hooks, db):
    hooks.post(
        "/v1/webhooks/voice/tool/flag-account",
        json=vapi({"flag_note": "Store closed permanently"}),
        headers=H,
    )
    assert db.scalar(select(ClientFlag.note).where(ClientFlag.client_id == CID)) == "Store closed permanently"
    e = db.scalar(select(Escalation).where(Escalation.client_id == CID))
    assert "closed" in e.reason.lower() and "Store closed permanently" in e.summary


def _sent_text(db, mid, channel="viber"):
    from datetime import UTC, datetime

    from app.models import EngineCycle, ReminderAttempt, ReminderQueue

    cyc = EngineCycle(
        start_at=datetime(2026, 12, 9, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 16, 16, tzinfo=UTC),
        status="open",
    )
    db.add(cyc)
    db.flush()
    row = ReminderQueue(
        cycle_id=cyc.id, group_key="G1", parent_key="group 1", kind="TEXT", channel=channel, status="SENT",
        contact_number="639171234567", shadow=False, priority=1, invoice_snapshot={},
    )  # fmt: skip
    db.add(row)
    db.flush()
    db.add(ReminderAttempt(queue_id=row.id, channel=channel, provider="telerivet", outcome="SENT",
                           provider_message_id=mid))  # fmt: skip
    db.commit()
    return row


def test_a_telerivet_delivery_receipt_marks_the_reminder_delivered(hooks, db):
    row = _sent_text(db, "SM123")
    r = hooks.post(
        "/v1/webhooks/sms",
        json={"event": "send_status", "id": "SM123", "status": "delivered", "secret": "s1"},
    )
    assert r.status_code == 200 and r.json() == {"messages": []}
    db.refresh(row)
    assert row.status == "DELIVERED" and hooks.seen == []


def test_a_telerivet_receipt_can_arrive_as_a_form_post(hooks, db):
    row = _sent_text(db, "SM124")
    r = hooks.post(
        "/v1/webhooks/sms",
        data={"event": "send_status", "id": "SM124", "status": "delivered", "secret": "s1"},
    )
    assert r.status_code == 200
    db.refresh(row)
    assert row.status == "DELIVERED"


def test_a_receipt_with_the_wrong_secret_is_refused_and_changes_nothing(hooks, db):
    row = _sent_text(db, "SM125")
    r = hooks.post(
        "/v1/webhooks/sms",
        json={"event": "send_status", "id": "SM125", "status": "delivered", "secret": "bad"},
    )
    assert r.status_code == 403
    db.refresh(row)
    assert row.status == "SENT"


def test_a_telerivet_failure_receipt_starts_the_fallback(hooks, db):
    row = _sent_text(db, "SM126", channel="viber")
    hooks.post(
        "/v1/webhooks/sms", json={"event": "send_status", "id": "SM126", "status": "failed", "secret": "s1"}
    )
    db.refresh(row)
    assert row.status == "PENDING" and row.channel == "whatsapp"  # the next channel in the chain


def test_a_receipt_for_a_message_we_did_not_send_is_acknowledged_and_ignored(hooks):
    r = hooks.post(
        "/v1/webhooks/sms", json={"event": "send_status", "id": "nope", "status": "delivered", "secret": "s1"}
    )
    assert r.status_code == 200


def test_whatsapp_status_callback_needs_a_valid_signature(hooks, db):
    row = _sent_text(db, "SMwa1", channel="whatsapp")
    form = {"MessageSid": "SMwa1", "MessageStatus": "delivered"}
    assert hooks.post("/v1/webhooks/whatsapp/status", data=form).status_code == 403
    sig = sign("https://core.example/v1/webhooks/whatsapp/status", form)
    ok = hooks.post("/v1/webhooks/whatsapp/status", data=form, headers={"X-Twilio-Signature": sig})
    assert ok.status_code == 200
    db.refresh(row)
    assert row.status == "DELIVERED"


def test_callback_endpoint_answers_the_notice_and_rejects_a_bad_secret(client, monkeypatch, db):
    from app.config import get_settings

    monkeypatch.setenv("VOICE_WEBHOOK_SECRET", "vs")
    monkeypatch.setenv("OUTBOUND_ENABLED", "false")
    get_settings.cache_clear()
    body = {
        "message": {
            "type": "assistant-request",
            "call": {"id": "c1", "customer": {"number": "+639189999999"}},
        }
    }
    assert (
        client.post("/v1/webhooks/voice/callback", json=body, headers={"x-vapi-secret": "no"}).status_code
        == 403
    )
    r = client.post("/v1/webhooks/voice/callback", json=body, headers={"x-vapi-secret": "vs"})
    assert r.status_code == 200 and "outgoing calls only" in r.json()["assistant"]["firstMessage"]
    assert "text" not in r.json()["assistant"]["firstMessage"]  # an unknown caller is not promised a text
    other = client.post(
        "/v1/webhooks/voice/callback",
        json={"message": {"type": "status-update"}},
        headers={"x-vapi-secret": "vs"},
    )
    assert other.json() == {}


def test_send_statement_email_asks_again_for_an_unclear_address(hooks, db):
    r = hooks.post(
        "/v1/webhooks/voice/tool/send-statement-email", json=vapi({"confirmed_email": "maria at"}), headers=H
    )
    assert "spell" in r.json()["results"][0]["result"].lower()


def test_send_statement_email_while_locked_hands_over_to_ar_and_sends_nothing(hooks, db):
    r = hooks.post("/v1/webhooks/voice/tool/send-statement-email",
                   json=vapi({"confirmed_email": "maria@example.com"}), headers=H)  # fmt: skip
    text = r.json()["results"][0]["result"]
    assert "notify_ar_team" in text and "sent" not in text.lower().split("could not")[0]


def test_send_statement_email_needs_the_voice_secret(hooks, db):
    r = hooks.post("/v1/webhooks/voice/tool/send-statement-email", json=vapi({"confirmed_email": "a@b.ph"}))
    assert r.status_code == 403


def test_send_statement_tool_emails_the_latest_statement_as_a_file(db):
    from app.agent.voice import send_statement_tool

    sent = []
    tc = {"toolCallId": "t9", "args": {"confirmed_email": "Maria@Example.com"}}
    out = send_statement_tool(
        db, client_id=CID, tc=tc,
        load=lambda cid: ("ACME statement.pdf", b"%PDF-1.4"),
        send=lambda to, filename, data: sent.append((to, filename, data)),
    )  # fmt: skip
    assert sent == [("maria@example.com", "ACME statement.pdf", b"%PDF-1.4")]
    assert "maria@example.com" in out["results"][0]["result"]


def test_send_statement_tool_without_a_statement_hands_over_to_ar(db):
    from app.agent.voice import send_statement_tool

    tc = {"toolCallId": "t9", "args": {"confirmed_email": "maria@example.com"}}
    out = send_statement_tool(db, client_id=CID, tc=tc, load=lambda cid: None, send=lambda *a: None)
    assert "notify_ar_team" in out["results"][0]["result"]


def _tool_calls(name, args):
    body = vapi(args)
    body["message"]["type"] = "tool-calls"
    body["message"]["toolCallList"][0]["function"]["name"] = name
    return body


def test_tool_calls_sent_to_the_assistant_server_url_reach_the_right_tool(hooks, db):
    r = hooks.post(
        "/v1/webhooks/voice/end-of-call",
        json=_tool_calls("flag_account", {"flag_note": "wrong person"}),
        headers=H,
    )
    assert r.status_code == 200 and r.json()["results"][0]["toolCallId"] == "t1"
    assert db.scalar(select(ClientFlag.note).where(ClientFlag.client_id == CID)) == "wrong person"
    n = hooks.post(
        "/v1/webhooks/voice/end-of-call",
        json=_tool_calls("notify_ar_team", {"reason": "wants a callback"}),
        headers=H,
    )
    assert "notified" in n.json()["results"][0]["result"]


def test_an_unknown_tool_at_the_server_url_gets_a_safe_answer(hooks, db):
    r = hooks.post("/v1/webhooks/voice/end-of-call", json=_tool_calls("do_magic", {}), headers=H)
    assert "notify_ar_team" in r.json()["results"][0]["result"]


def test_tool_calls_at_the_server_url_still_need_the_secret(hooks, db):
    r = hooks.post("/v1/webhooks/voice/end-of-call", json=_tool_calls("flag_account", {"flag_note": "x"}))
    assert r.status_code == 403


def test_a_voicemail_never_becomes_an_escalation(hooks, db):
    class Stub:
        def invoke(self, _):
            return type("M", (), {"content": '{"needs_ar": true, "summary": "Left a voicemail"}'})()

    greeting = (
        "AI: hello\nUser: The person you are calling is not available, please leave a message " + "x" * 150
    )
    hooks.app.dependency_overrides[webhooks.get_voice_model] = lambda: Stub()
    r = hooks.post(
        "/v1/webhooks/voice/end-of-call", json=report(greeting, endedReason="voicemail"), headers=H
    )
    assert r.json()["safety_escalation"] is False
    assert db.scalar(select(func.count()).select_from(Escalation)) == 0


def test_ar_callback_from_the_sales_router_texts_the_ar_client_and_needs_its_secret(client, monkeypatch, db):
    """The Sales callback router (n8n, not ours) hands AR callers on with {phone, callId, dryRun} and x-callback-secret."""
    from sqlalchemy import select

    from app.config import get_settings
    from app.models import CallbackLog

    monkeypatch.setenv("AR_CALLBACK_SECRET", "cb")
    monkeypatch.setenv("OUTBOUND_ENABLED", "false")
    get_settings.cache_clear()
    body = {"phone": "+639189999999", "callId": "c9", "dryRun": False}
    url = "/v1/webhooks/voice/ar-callback"
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, json=body, headers={"x-callback-secret": "no"}).status_code == 403
    r = client.post(url, json=body, headers={"x-callback-secret": "cb"})
    assert r.status_code == 200 and r.json()["result"] == "unknown_caller"
    row = db.scalar(select(CallbackLog))
    assert (row.phone, row.last_call_id, row.done_at) == ("639189999999", "c9", None)
    assert (
        client.post(url, json={"callId": "x"}, headers={"x-callback-secret": "cb"}).json()["result"]
        == "ignored"
    )


def test_ar_callback_is_refused_while_no_secret_is_set(client, monkeypatch, db):
    from app.config import get_settings

    monkeypatch.delenv("AR_CALLBACK_SECRET", raising=False)
    get_settings.cache_clear()
    r = client.post(
        "/v1/webhooks/voice/ar-callback", json={"phone": "+639171234567"}, headers={"x-callback-secret": ""}
    )
    assert r.status_code == 403
