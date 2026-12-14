"""Messages the AR team sends from the dashboard show what the provider reported (delivered / undelivered with its
code), and a client's reply is saved before the AI reads it, so an AI failure never loses it."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.config import Settings
from app.engine.delivery import apply_receipt
from app.models import ClientMessage, EngineAlert

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)


def out_msg(db, sid="SM1"):
    m = ClientMessage(client_id="ACME___1", company_key="acme", channel="whatsapp", direction="out", body="Hello",
                      external_id=sid, occurred_at=NOW, cycle_start=NOW, author="ar", sent_by="Prince")  # fmt: skip
    db.add(m)
    db.commit()
    return m


def test_a_receipt_for_an_ar_message_is_kept_on_it(db):
    m = out_msg(db)
    assert apply_receipt(db, Settings(), "SM1", "failed", NOW, "63012") == "MESSAGE_FAILED"
    db.refresh(m)
    assert m.delivery_status == "failed" and m.delivery_error == "63012"


def test_delivered_is_never_undone_by_a_late_failure(db):
    m = out_msg(db)
    apply_receipt(db, Settings(), "SM1", "delivered", NOW, None)
    apply_receipt(db, Settings(), "SM1", "failed", NOW, "63012")
    db.refresh(m)
    assert m.delivery_status == "delivered" and m.delivery_error == ""


def test_an_unknown_message_is_still_unknown(db):
    assert apply_receipt(db, Settings(), "SMnope", "delivered", NOW, None) == "UNKNOWN_MESSAGE"


def test_the_conversation_shows_undelivered_with_the_reason(db):
    from app.domain.timeline import build_timeline

    m = out_msg(db)
    apply_receipt(db, Settings(), "SM1", "failed", NOW, "63012")
    ev = next(e for e in build_timeline(db, "ACME___1")["events"] if e["ref"] == f"m{m.id}")
    assert ev["status"] == "failed"
    assert "63012" in ev["detail"]["error"] and "WhatsApp" in ev["detail"]["error"]


def test_a_delivered_ar_message_says_delivered(db):
    from app.domain.timeline import build_timeline

    m = out_msg(db)
    apply_receipt(db, Settings(), "SM1", "delivered", NOW, None)
    ev = next(e for e in build_timeline(db, "ACME___1")["events"] if e["ref"] == f"m{m.id}")
    assert ev["status"] == "delivered"


# ---- a reply is saved before the AI reads it -------------------------------------------------------------------------
class BrokenModel:
    model_name = "x"

    def __getattr__(self, name):
        raise RuntimeError("OpenAI error 429: insufficient_quota")


def test_an_ai_failure_keeps_the_reply_and_raises_an_urgent_alert(db, monkeypatch):
    from app.agent import service

    def boom(*a, **kw):
        raise RuntimeError("OpenAI error 429: insufficient_quota")

    monkeypatch.setattr(service, "run_agent", boom)
    client = {"client_id": "ACME___1", "client_name": "ACME TRADING"}
    with pytest.raises(RuntimeError):
        service.handle_inbound(db, model=BrokenModel(), zoho=None, client=client, channel="whatsapp",
                               message="We paid yesterday", external_id="whatsapp-SMin1")  # fmt: skip
    db.rollback()
    saved = db.scalar(select(ClientMessage).where(ClientMessage.external_id == "whatsapp-SMin1"))
    assert saved is not None and saved.body == "We paid yesterday" and saved.direction == "in"
    alert = db.scalar(select(EngineAlert))
    assert alert.severity == "urgent" and alert.category == "ai" and "ACME TRADING" in alert.title
    assert "We paid yesterday" in alert.detail


def test_the_same_reply_arriving_again_is_answered_once_the_ai_works(db, monkeypatch):
    from app.agent import service

    calls = []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("down")
        return {"reply_text": "Thanks", "suppressed": False, "summary": "", "notified_ar": False,
                "promise_recorded": False, "guard_notes": [], "tool_log": []}  # fmt: skip

    monkeypatch.setattr(service, "run_agent", flaky)
    client = {"client_id": "ACME___1", "client_name": "ACME TRADING"}
    kw = dict(
        model=BrokenModel(),
        zoho=None,
        client=client,
        channel="whatsapp",
        message="hi",
        external_id="whatsapp-SMin2",
    )
    with pytest.raises(RuntimeError):
        service.handle_inbound(db, **kw)
    db.rollback()
    draft, duplicate = service.handle_inbound(db, **kw)
    assert draft.reply_text == "Thanks" and duplicate is False
    assert db.query(ClientMessage).filter(ClientMessage.external_id == "whatsapp-SMin2").count() == 1


def test_an_unreadable_attachment_does_not_lose_the_message(db, monkeypatch):
    from app.agent import inbound

    seen = {}
    monkeypatch.setattr(
        inbound,
        "handle_inbound",
        lambda session, **kw: seen.update(kw) or (type("D", (), {"id": 1, "status": "draft"})(), False),
    )
    clients = [{"client_id": "ACME___1", "client_name": "ACME", "phone": "639171234567"}]

    def broken(url):
        raise RuntimeError("OpenAI down")

    inbound.process_inbound(db, model=None, zoho=None, clients=clients, read_media=broken, parsed={
        "channel": "whatsapp", "phone": "639171234567", "text": "see attached", "message_id": "SM3",
        "attachment_url": "https://x/1"})  # fmt: skip
    assert seen["message"].startswith("see attached") and "could not be read" in seen["message"]
