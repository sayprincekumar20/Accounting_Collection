"""Customers who call back Grace's AR number: one thank-you SMS per 6 hours (AR clients only), a To do item for AR, never
a call back. Everything is locked while OUTBOUND_ENABLED is off: the caller is still recorded and AR still sees the item."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import Settings
from app.engine.callbacks import NOTICE, NOTICE_UNKNOWN, SMS_TEXT, handle_callback, mark_done, open_callbacks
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


def test_known_client_gets_one_sms_and_a_to_do_item(db):
    sent = Sent()
    out = run(db, sent)
    assert out["result"] == "sms_sent" and out["client_id"] == "C1" and out["known"] is True
    assert sent.calls == [("sms", {"phone": "639171234567"}, SMS_TEXT)]
    assert SMS_TEXT == ("Thank you for calling Rare Global Food. Our Accounts Receivable team will call you back "
                        "shortly about your account.")  # fmt: skip
    row = db.scalar(select(CallbackLog))
    assert (row.call_count, row.sms_count, row.client_id, row.done_at) == (1, 1, "C1", None)
    assert db.scalar(select(EngineAlert)) is None  # a To do item, not an engine alert
    items = open_callbacks(db)
    assert [(i["phone"], i["client_id"], i["client_name"], i["calls"]) for i in items] == [
        ("639171234567", "C1", "Test Client", 1)
    ]


def test_second_call_within_six_hours_gets_no_second_sms(db):
    sent = Sent()
    run(db, sent)
    out = run(db, sent, now=NOW + timedelta(hours=5))
    assert out["result"] == "sms_suppressed" and len(sent.calls) == 1
    assert db.scalar(select(CallbackLog)).call_count == 2
    out = run(db, sent, now=NOW + timedelta(hours=6, minutes=1))
    assert out["result"] == "sms_sent" and len(sent.calls) == 2


def test_locked_outbound_records_the_call_but_sends_nothing(db):
    from app.outbound import OutboundDisabled

    def locked(*a, **k):
        raise OutboundDisabled("locked")

    out = run(db, locked, s=Settings(outbound_enabled=False))
    assert out["result"] == "sms_locked"
    row = db.scalar(select(CallbackLog))
    assert row.call_count == 1 and row.sms_count == 0 and row.last_sms_at is None
    assert len(open_callbacks(db)) == 1


def test_unknown_caller_gets_no_text_but_is_logged(db):
    sent = Sent()
    out = run(db, sent, phone="+639189999999")
    assert out["result"] == "unknown_caller" and out["known"] is False and sent.calls == []
    assert [(i["phone"], i["client_name"]) for i in open_callbacks(db)] == [("639189999999", "")]


def test_dry_run_sends_nothing(db):
    sent = Sent()
    assert run(db, sent, dry=True)["result"] == "dry_run" and sent.calls == []


def test_done_closes_the_item_and_a_new_call_reopens_it(db):
    sent = Sent()
    run(db, sent)
    assert mark_done(db, "639171234567", who="Ana") is True
    row = db.scalar(select(CallbackLog))
    assert row.done_by == "Ana" and row.done_at is not None and open_callbacks(db) == []
    assert mark_done(db, "639170000000", who="Ana") is False
    run(db, sent, now=NOW + timedelta(hours=1))
    assert [i["calls"] for i in open_callbacks(db)] == [2]
    assert db.scalar(select(CallbackLog)).done_by is None


def test_our_own_numbers_and_junk_numbers_are_ignored(db):
    sent = Sent()
    assert run(db, sent, phone="09450000000")["result"] == "ignored"
    assert run(db, sent, phone="anonymous")["result"] == "ignored"
    assert sent.calls == [] and db.scalar(select(CallbackLog)) is None


def test_notices_say_outgoing_only_and_only_promise_a_text_to_clients():
    assert NOTICE == ("Thank you for calling Rare Global Food. This line is for outgoing calls only. We'll send you a "
                      "text, and our Accounts Receivable team will call you back shortly. Have a good day!")  # fmt: skip
    assert "outgoing calls only" in NOTICE_UNKNOWN and "text" not in NOTICE_UNKNOWN
    assert NOTICE_UNKNOWN.endswith("Have a good day!")


def test_api_lists_open_callbacks_and_marks_one_done(client, db):
    run(db, Sent())
    h = {"X-Acting-User": "Ana"}
    r = client.get("/v1/callbacks", headers=h)
    assert r.status_code == 200 and [i["phone"] for i in r.json()["items"]] == ["639171234567"]
    assert client.post("/v1/callbacks/639171234567/done", headers=h).json() == {
        "phone": "639171234567",
        "done_by": "Ana",
    }
    assert client.get("/v1/callbacks", headers=h).json()["items"] == []
    assert client.post("/v1/callbacks/639170000000/done", headers=h).status_code == 404
