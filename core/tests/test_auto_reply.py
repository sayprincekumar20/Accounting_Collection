import base64
from email import message_from_bytes

import pytest
from sqlalchemy import func, select

from app.agent import service
from app.config import Settings
from app.models import ClientMessage, ReplyDraft
from app.outbound import OutboundDisabled
from app.senders.dispatch import dispatch
from app.services import channel_modes
from tests.fakes_agent import FakeZoho, ScriptedModel
from tests.test_context_api import CID, KEY, fake_client

OPEN = dict(
    outbound_enabled=True, telerivet_api_key="k", telerivet_project_id="PJa", telerivet_sms_phone_id="PNsms",
    telerivet_viber_project_id="PJv", sms_viber_route_id="PNviber", twilio_account_sid="AC1",
    whatsapp_auth_token="tok", twilio_whatsapp_number="whatsapp:+639450000001", gmail_client_id="ci",
    gmail_client_secret="cs", gmail_refresh_token="rt", gmail_business_email="grace@x.ph",
)  # fmt: skip


def settings(**over):
    return Settings(_env_file=None, **{**OPEN, **over})


class Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class Http:
    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return Resp({"access_token": "at"} if "oauth2" in url else {"id": "p1", "sid": "SM1"})


# ---- the lock: while it is on, every channel refuses before any request ----
@pytest.mark.parametrize("channel,to", [("sms", {"phone": "639171234567"}), ("viber", {"phone": "639171234567"}),
                                        ("whatsapp", {"phone": "639171234567"}), ("email", {"email": "a@b.ph"})])  # fmt: skip
def test_every_channel_refuses_while_locked_and_makes_no_request(channel, to):
    http = Http()
    with pytest.raises(OutboundDisabled):
        dispatch(channel, to, "hi", settings=settings(outbound_enabled=False), http=http)
    assert http.calls == []


def test_voice_is_never_sent_by_the_backend():
    with pytest.raises(ValueError):
        dispatch("voice", {}, "hi", settings=settings(), http=Http())


# ---- what each provider receives once it is allowed ----
def test_sms_and_viber_go_out_on_their_own_routes():
    http = Http()
    dispatch("sms", {"phone": "639171234567"}, "hello", settings=settings(), http=http)
    dispatch("viber", {"phone": "639171234567"}, "hello", settings=settings(), http=http)
    (u1, k1), (u2, k2) = http.calls
    assert u1.endswith("/projects/PJa/messages/send") and k1["json"]["route_id"] == "PNsms"
    assert u2.endswith("/projects/PJv/messages/send") and k2["json"]["route_id"] == "PNviber"
    assert k1["json"]["to_number"] == "+639171234567" and k1["auth"] == ("k", "")


def test_whatsapp_goes_out_from_our_number_to_the_client():
    http = Http()
    dispatch("whatsapp", {"phone": "639171234567"}, "hello", settings=settings(), http=http)
    url, kw = http.calls[0]
    assert url.endswith("/Accounts/AC1/Messages.json")
    assert kw["data"] == {"From": "whatsapp:+639450000001", "To": "whatsapp:+639171234567", "Body": "hello"}


def test_email_is_a_threaded_reply_to_the_sender():
    http = Http()
    dispatch("email", {"email": "owner@acme.ph", "subject": "overdue", "thread_id": "T9", "in_reply_to": "<m1@x>"},
             "Thanks, noted.", settings=settings(), http=http)  # fmt: skip
    _, (url, kw) = http.calls
    assert url.endswith("/users/me/messages/send") and kw["json"]["threadId"] == "T9"
    assert kw["headers"]["Authorization"] == "Bearer at"
    m = message_from_bytes(base64.urlsafe_b64decode(kw["json"]["raw"]))
    assert m["To"] == "owner@acme.ph" and m["Subject"] == "Re: overdue" and m["In-Reply-To"] == "<m1@x>"


def test_missing_provider_settings_is_an_error_not_a_silent_send():
    with pytest.raises(RuntimeError):
        dispatch("sms", {"phone": "639171234567"}, "hi", settings=settings(telerivet_api_key=""), http=Http())


# ---- the agent decides: auto sends, review waits ----
def run(db, *, mode, send, reply="Thanks, noted.", script=None, reply_to=None):
    if mode:
        channel_modes.set_mode(db, channel="sms", mode=mode, who="Prince")
    model = ScriptedModel(
        script=script or [("", [("submit_reply", {"reply_text": reply, "summary": "ack"})])]
    )
    return service.handle_inbound(
        db, model=model, zoho=FakeZoho(), client=fake_client(), channel="sms", message="hello", external_id="s1",
        reply_to={"phone": "639171234567"} if reply_to is None else reply_to, send=send,
    )  # fmt: skip


def test_review_mode_is_the_default_and_never_sends(db):
    sent = []
    draft, _ = run(db, mode=None, send=lambda *a: sent.append(a))
    assert draft.status == "draft" and sent == []


def test_auto_mode_sends_to_the_sender_and_records_it(db):
    sent = []
    draft, _ = run(db, mode="auto", send=lambda ch, to, text: sent.append((ch, to, text)) or {})
    assert sent == [("sms", {"phone": "639171234567"}, "Thanks, noted.")]
    assert draft.status == "sent" and draft.sent_at and draft.reviewed_by == "agent (automatic)"
    out = db.scalar(select(ClientMessage).where(ClientMessage.direction == "out"))
    assert out.body == "Thanks, noted." and out.channel == "sms"


def test_auto_mode_while_locked_leaves_a_draft_with_a_note(db):
    def locked(*a):
        raise OutboundDisabled("locked")

    draft, _ = run(db, mode="auto", send=locked)
    assert draft.status == "draft" and "Not sent: outbound sending is locked" in draft.guard_notes
    assert (
        db.scalar(select(func.count()).select_from(ClientMessage).where(ClientMessage.direction == "out"))
        == 0
    )


def test_a_provider_error_leaves_a_draft_and_the_error(db):
    def boom(*a):
        raise RuntimeError("gateway down")

    draft, _ = run(db, mode="auto", send=boom)
    assert draft.status == "draft" and "gateway down" in draft.send_error


def test_no_address_means_no_send(db):
    sent = []
    draft, _ = run(db, mode="auto", send=lambda *a: sent.append(a), reply_to={})
    assert draft.status == "draft" and sent == []


def test_an_open_handoff_suppresses_the_reply_and_nothing_is_sent(db):
    from app.services import context as svc

    svc.add_escalation(
        db, actor="x", client_id=CID, client_name="ACME", channel="sms", reason="wants a person", summary="s"
    )
    sent = []
    draft, _ = run(db, mode="auto", send=lambda *a: sent.append(a))
    assert draft.status == "suppressed" and sent == []


def test_escalating_during_this_message_still_sends_the_follow_up_reply(db):
    sent = []
    script = [("", [("notify_ar_team", {"reason": "wants a statement", "summary": "asked for a statement"})]),
              ("", [("submit_reply", {"reply_text": "Our accounts team will follow up.", "summary": "x"})])]  # fmt: skip
    draft, _ = run(db, mode="auto", send=lambda *a: sent.append(a) or {}, script=script)
    assert draft.status == "sent" and draft.notified_ar is True and len(sent) == 1


def test_the_same_message_is_not_sent_twice(db):
    sent = []
    send = lambda *a: sent.append(a) or {}  # noqa: E731
    run(db, mode="auto", send=send)
    run(db, mode=None, send=send)
    assert len(sent) == 1


# ---- API ----
@pytest.fixture()
def api(client, monkeypatch):
    monkeypatch.setattr("app.api.context.build_clients", lambda *a, **k: [fake_client()])
    client.headers.update(KEY)
    client.headers.update({"X-Acting-User": "Prince%20Kumar"})
    return client


def test_modes_default_to_review_and_can_be_changed_by_a_named_person(api):
    r = api.get("/v1/agent/modes").json()
    assert r["modes"] == {"sms": "review", "viber": "review", "whatsapp": "review", "email": "review"}
    assert r["outbound_enabled"] is False
    assert api.put("/v1/agent/modes/sms", json={"mode": "auto"}).json()["modes"]["sms"] == "auto"
    assert api.put("/v1/agent/modes/voice", json={"mode": "auto"}).status_code == 422
    assert api.put("/v1/agent/modes/sms", json={"mode": "bogus"}).status_code == 422


def test_an_approved_draft_is_not_sent_while_locked_and_a_draft_cannot_be_sent_unapproved(api, db):
    d = ReplyDraft(client_id=CID, company_key="ACME", channel="sms", reply_text="Thanks", status="draft",
                   summary="", reply_to={"phone": "639171234567"})  # fmt: skip
    db.add(d)
    db.commit()
    assert api.post(f"/v1/agent/drafts/{d.id}/send").status_code == 409
    api.patch(f"/v1/agent/drafts/{d.id}", json={"status": "approved"})
    r = api.post(f"/v1/agent/drafts/{d.id}/send")
    assert r.status_code == 200 and r.json()["sent"] is False and r.json()["draft"]["status"] == "approved"
    assert any("locked" in n for n in r.json()["draft"]["guard_notes"])
