"""DryRunSender: records what would be sent and reaches nothing."""

import hashlib
import socket
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text

from app.engine.dryrun import DryRunSender
from app.models import ReminderAttempt, ReminderEvent, ReminderQueue


@pytest.fixture()
def queue_id(db):
    db.execute(
        text("insert into engine_cycles (id, start_at, end_at, status) values (1, now(), now(), 'open')")
    )
    row = ReminderQueue(
        cycle_id=1, group_key="ACME___639171234567", kind="TEXT", channel="sms", status="PENDING"
    )
    db.add(row)
    db.commit()
    return row.id


def test_it_writes_one_attempt_and_one_event_with_the_exact_text(db, queue_id):
    attempt = DryRunSender().send(db, queue_id=queue_id, channel="sms", text="Hello, invoice INV-1 is due.")
    assert attempt.outcome == "DRY_RUN" and attempt.dry_run is True and attempt.provider == "dryrun"
    assert attempt.message_text == "Hello, invoice INV-1 is due."
    assert attempt.message_hash == hashlib.sha256(b"Hello, invoice INV-1 is due.").hexdigest()
    assert attempt.finished_at is not None
    events = db.scalars(select(ReminderEvent)).all()
    assert [(e.event, e.detail) for e in events] == [("DRY_RUN_SENT", {"channel": "sms"})]
    assert len(db.scalars(select(ReminderAttempt)).all()) == 1


def test_it_reaches_nothing_even_when_the_network_is_broken_on_purpose(db, queue_id, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("the dry run touched the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)
    DryRunSender().send(db, queue_id=queue_id, channel="voice", text="call script")


def test_the_module_cannot_even_name_a_provider():
    source = (Path(__file__).resolve().parent.parent / "app" / "engine" / "dryrun.py").read_text(
        encoding="utf-8"
    )
    for word in ("senders", "httpx", "requests", "twilio", "telerivet", "vapi", "gmail", "socket"):
        assert word not in source.lower()
