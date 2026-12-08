"""Customers who call back the outbound-only number: one thank-you SMS per 6 hours, a dashboard alert for AR, never a call back.
Everything is locked while OUTBOUND_ENABLED is off: the caller is still recorded and AR still sees the alert."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import Settings
from app.engine.callbacks import NOTICE, handle_callback
from app.models import CallbackLog, EngineAlert

NOW = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)
CLIENTS = [{"client_id": "C1", "client_name": "Test Client", "phone": "09171234567"}]


class Sent:
    def __init__(self):
        self.calls = []

    def __call__(self, channel, to, text, **kw):
        self.calls.append((channel, to, text))
        return {"id": "m1"}


def run(db, sender, *, phone="+639171234567", s=None, dry=False, now=NOW):
    return handle_callback(db, s or Settings(outbound_enabled=True, sms_own_number="09450000000"),
                           phone_raw=phone, call_id="call1", clients=CLIENTS, now=now, dry_run=dry, send=sender)  # fmt: skip


def test_known_client_gets_one_sms_and_an_alert_for_ar(db):
    sent = Sent()
    out = run(db, sent)
    assert out["result"] == "sms_sent" and out["client_id"] == "C1"
    assert sent.calls[0][0] == "sms" and sent.calls[0][1] == {"phone": "639171234567"}
    assert "accounts team" in sent.calls[0][2] and "outgoing-only" in sent.calls[0][2]
    row = db.scalar(select(CallbackLog))
    assert (row.call_count, row.sms_count, row.client_id) == (1, 1, "C1")
    alert = db.scalar(select(EngineAlert))
    assert alert.category == "callback" and alert.status == "open" and "Test Client" in alert.title


def test_second_call_within_six_hours_gets_no_second_sms(db):
    sent = Sent()
    run(db, sent)
    out = run(db, sent, now=NOW + timedelta(hours=5))
    assert out["result"] == "sms_suppressed" and len(sent.calls) == 1
    assert db.scalar(select(CallbackLog)).call_count == 2
    out = run(db, sent, now=NOW + timedelta(hours=6, minutes=1))
    assert out["result"] == "sms_sent" and len(sent.calls) == 2


def test_locked_outbound_records_and_alerts_but_sends_nothing(db):
    from app.outbound import OutboundDisabled

    def locked(*a, **k):
        raise OutboundDisabled("locked")

    out = run(db, locked, s=Settings(outbound_enabled=False))
    assert out["result"] == "sms_locked"
    row = db.scalar(select(CallbackLog))
    assert row.call_count == 1 and row.sms_count == 0 and row.last_sms_at is None
    assert db.scalar(select(EngineAlert)) is not None


def test_dry_run_sends_nothing_and_unknown_numbers_are_treated_as_ar(db):
    sent = Sent()
    assert run(db, sent, dry=True)["result"] == "dry_run" and sent.calls == []
    out = run(db, sent, phone="+639189999999")
    assert out["result"] == "sms_sent" and out["client_id"] == ""
    assert "Not found" in db.scalar(select(EngineAlert).where(EngineAlert.key.like("%639189999999"))).detail


def test_our_own_numbers_and_junk_numbers_are_ignored(db):
    sent = Sent()
    assert run(db, sent, phone="09450000000")["result"] == "ignored"
    assert run(db, sent, phone="anonymous")["result"] == "ignored"
    assert sent.calls == [] and db.scalar(select(CallbackLog)) is None


def test_notice_says_outgoing_only():
    assert "only used for outgoing calls" in NOTICE
