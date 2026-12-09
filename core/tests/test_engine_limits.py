"""The daily limit per channel (100, voice included): no overshoot, overflow waits, the next morning's release goes first."""

from datetime import UTC, date, datetime
from threading import Barrier, Thread

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.limits import claim_for_send, release_quota_waiters, take_slot, used_today
from app.models import EngineCycle, ReminderEvent, ReminderQueue

DAY = date(2026, 12, 9)
S = Settings(engine_daily_limit=3)


def row(db, n, status="PENDING", channel="viber", kind="TEXT", priority=0):
    cyc = db.scalar(select(EngineCycle)) or EngineCycle(
        start_at=datetime(2026, 12, 8, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
        status="open",
    )
    db.add(cyc)
    db.flush()
    r = ReminderQueue(
        cycle_id=cyc.id, group_key=f"G{n}", kind=kind, channel=channel, status=status, priority=priority
    )
    db.add(r)
    db.commit()
    return r


def test_only_the_limit_gets_through_per_channel_and_day(db):
    assert [take_slot(db, "viber", DAY, 3, shadow=False) for _ in range(5)] == [
        True,
        True,
        True,
        False,
        False,
    ]
    assert take_slot(db, "sms", DAY, 3, shadow=False) is True  # another channel has its own count
    assert take_slot(db, "viber", date(2026, 12, 10), 3, shadow=False) is True  # a new day starts fresh
    assert used_today(db, DAY, shadow=False) == {"viber": 3, "sms": 1}


def test_shadow_sends_do_not_use_up_the_real_limit(db):
    for _ in range(3):
        assert take_slot(db, "viber", DAY, 3, shadow=True)
    assert take_slot(db, "viber", DAY, 3, shadow=False) is True
    assert used_today(db, DAY, shadow=True) == {"viber": 3}


def test_voice_calls_count_against_their_own_limit_too(db):
    assert [take_slot(db, "voice", DAY, 3, shadow=False) for _ in range(4)] == [True, True, True, False]


def test_two_workers_at_the_same_moment_cannot_overshoot(db):
    from app.db import get_engine

    barrier, results = Barrier(8), []

    def work():
        with Session(get_engine()) as s:
            barrier.wait()
            results.append(take_slot(s, "viber", DAY, 3, shadow=False))

    threads = [Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 3


def test_a_row_over_the_limit_waits_with_a_reason_and_an_event(db):
    rows = [row(db, n) for n in range(4)]
    got = [claim_for_send(db, r, S, DAY) for r in rows]
    assert got == [True, True, True, False]
    db.expire_all()
    assert [r.status for r in rows] == ["PROCESSING"] * 3 + ["WAITING_QUOTA"]
    assert rows[3].reason_code == "DAILY_LIMIT" and rows[0].claimed_at is not None
    ev = db.scalars(select(ReminderEvent).where(ReminderEvent.queue_id == rows[3].id)).all()
    assert [e.reason_code for e in ev] == ["DAILY_LIMIT"]


def test_a_row_that_is_not_pending_is_never_claimed_twice(db):
    r = row(db, 1)
    assert claim_for_send(db, r, S, DAY) is True
    assert claim_for_send(db, r, S, DAY) is False  # already PROCESSING: no second slot, no second send
    assert used_today(db, DAY, shadow=False) == {"viber": 1}


def test_the_next_morning_release_puts_waiting_rows_ahead_of_new_ones(db):
    waiting = row(db, 1, status="WAITING_QUOTA", priority=5)
    fresh = row(db, 2, status="PENDING", priority=0)
    sent = row(db, 3, status="SENT", priority=1)
    assert release_quota_waiters(db) == 1
    db.expire_all()
    assert waiting.status == "PENDING" and sent.status == "SENT"
    assert waiting.priority < fresh.priority
