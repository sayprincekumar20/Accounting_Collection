"""Scheduler: due jobs run once per interval, a failing job is recorded and does not stop the others, one leader only."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import Settings
from app.db import get_engine
from app.engine import scheduler
from app.engine.scheduler import Leader, tick
from app.models import EngineRun, EngineSchedule

T0 = datetime(2026, 12, 9, 5, 0, tzinfo=UTC)  # Wednesday 13:00 Manila


def runs(db):
    db.expire_all()
    return db.scalars(select(EngineRun).order_by(EngineRun.id)).all()


def test_heartbeat_runs_when_first_due_then_waits_its_interval(db):
    # sales_decisions (retries of AR decisions to the Sales Platform) is the other job seeded on, also every 5 minutes
    assert tick(db, T0) == ["heartbeat", "sales_decisions"]
    assert tick(db, T0 + timedelta(minutes=1)) == []
    assert tick(db, T0 + timedelta(minutes=5)) == ["heartbeat", "sales_decisions"]
    beats = [r for r in runs(db) if r.job == "heartbeat"]
    assert len(beats) == 2 and all(r.ok for r in runs(db))


def test_a_failing_job_is_recorded_and_the_next_job_still_runs(db, monkeypatch):
    def boom(_s):
        raise RuntimeError("provider exploded " + "x" * 600)

    ran = []
    monkeypatch.setitem(scheduler.JOBS, "bad", boom)
    monkeypatch.setitem(scheduler.JOBS, "good", lambda _s: ran.append(1) or {"done": 1})
    for job in ("bad", "good"):
        db.add(EngineSchedule(job=job, days=[0, 1, 2, 3, 4, 5, 6], every_minutes=5))
    db.commit()
    assert set(tick(db, T0)) >= {"bad", "good"}
    by_job = {r.job: r for r in runs(db)}
    assert (
        by_job["bad"].ok is False
        and len(by_job["bad"].error) <= 500
        and "provider exploded" in by_job["bad"].error
    )
    assert by_job["good"].ok is True and by_job["good"].counters == {"done": 1} and ran == [1]


def test_a_disabled_job_does_not_run(db):
    tick(db, T0 - timedelta(hours=1))  # seeds the schedule
    for job in ("heartbeat", "sales_decisions"):  # the two jobs seeded on
        db.get(EngineSchedule, job).enabled = False
    db.commit()
    assert tick(db, T0) == []


def test_only_one_leader_at_a_time(migrated_db):
    engine = get_engine()
    first, second = Leader(engine), Leader(engine)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
        first.release()
        assert second.acquire() is True
    finally:
        first.release()
        second.release()


def test_the_scheduler_is_off_unless_switched_on():
    assert Settings().engine_scheduler_enabled is False
