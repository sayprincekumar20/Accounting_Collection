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


@pytest.fixture()
def hooks(client, monkeypatch):
    """Webhook client without the service key (providers cannot send it) and a runner that records instead of drafting."""
    monkeypatch.setenv("SMS_WEBHOOK_SECRETS", "s1,s2")
    monkeypatch.setenv("SMS_VIBER_ROUTE_ID", "PHV")
    monkeypatch.setenv("SMS_OWN_NUMBER", "09170000000")
    monkeypatch.setenv("WHATSAPP_AUTH_TOKEN", "wa-token")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://core.example")
    monkeypatch.setenv("VOICE_WEBHOOK_SECRET", "vs")
    get_settings.cache_clear()
    seen = []
    client.app.dependency_overrides[webhooks.get_inbound_runner] = lambda: seen.append
    client.headers.pop("X-API-Key", None)
    client.seen = seen
    yield client
    get_settings.cache_clear()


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
