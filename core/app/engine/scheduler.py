"""The reminder engine's clock. One process at a time (Postgres advisory lock) runs the jobs that are due in Manila time.

The scheduler never sends anything itself: a job that sends must call engine.guard.check_send. A job that raises is
recorded in engine_runs and does not stop the loop or the other jobs."""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.db import get_engine
from app.engine.delivery import quota_release_job, text_release_job
from app.engine.jobs import (
    bounce_watch_job,
    close_out_job,
    health_check_job,
    promise_recheck_job,
    queue_build_job,
    silence_watch_job,
    weekly_fix_csv_job,
    weekly_report_job,
)
from app.engine.sales import sales_decisions_job
from app.engine.schedule import DEFAULT_WINDOWS, Window, is_due
from app.engine.voice import voice_pump_job
from app.models import EngineRun, EngineSchedule

log = logging.getLogger("engine.scheduler")
LOCK_KEY = 7420001

JOBS: dict[str, Callable[[Session], dict[str, Any]]] = {
    "heartbeat": lambda _session: {},
    "queue_build": queue_build_job,
    "text_release": text_release_job,
    "quota_release": quota_release_job,
    "voice_pump": voice_pump_job,
    "close_out": close_out_job,
    "health_check": health_check_job,
    "bounce_watch": bounce_watch_job,
    "promise_recheck": promise_recheck_job,
    "silence_watch": silence_watch_job,
    "weekly_report": weekly_report_job,
    "weekly_fix_csv": weekly_fix_csv_job,
    "sales_decisions": sales_decisions_job,
}


class Leader:
    """Holds the advisory lock on its own connection for as long as it is the leader."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._conn: Connection | None = None

    def acquire(self) -> bool:
        if self._conn is not None:
            return True
        conn = self._engine.connect()
        got = bool(conn.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar())
        if got:
            self._conn = conn
        else:
            conn.close()
        return got

    def release(self) -> None:
        if self._conn is None:
            return
        try:
            self._conn.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
        finally:
            self._conn.close()
            self._conn = None


def _seed(session: Session) -> None:
    for w in DEFAULT_WINDOWS:
        if session.get(EngineSchedule, w.job) is None:
            session.add(
                EngineSchedule(
                    job=w.job,
                    days=list(w.days),
                    start_time=w.start,
                    end_time=w.end,
                    every_minutes=w.every_minutes,
                    tz=w.tz,
                    enabled=w.enabled,
                )
            )
    session.commit()


def tick(session: Session, now_utc: datetime) -> list[str]:
    """Run every enabled job that is due at now_utc. Returns the names that ran."""
    _seed(session)
    ran: list[str] = []
    for row in session.scalars(select(EngineSchedule).order_by(EngineSchedule.job)).all():
        job = JOBS.get(row.job)
        if job is None or not row.enabled:
            continue
        last = session.scalar(select(func.max(EngineRun.started_at)).where(EngineRun.job == row.job))
        window = Window(row.job, tuple(row.days), row.start_time, row.end_time, row.every_minutes, row.tz)
        if not is_due(window, now_utc, last):
            continue
        run = EngineRun(job=row.job, started_at=now_utc)
        try:
            run.counters = job(session) or {}
            run.ok = True
        except Exception as exc:  # a job must never stop the loop
            session.rollback()
            run.ok, run.error = False, f"{type(exc).__name__}: {exc}"[:500]
            log.exception("engine job %s failed", row.job)
        run.finished_at = datetime.now(UTC)
        session.add(run)
        session.commit()
        ran.append(row.job)
    return ran


async def loop(interval_seconds: float = 30) -> None:
    """Start with ENGINE_SCHEDULER_ENABLED=true. Only the process holding the lock runs jobs."""
    leader = Leader(get_engine())

    def once() -> None:
        if not leader.acquire():
            return
        with Session(get_engine()) as session:
            tick(session, datetime.now(UTC))

    try:
        while True:
            try:
                await asyncio.to_thread(once)
            except Exception:
                log.exception("engine scheduler pass failed")
            await asyncio.sleep(interval_seconds)
    finally:
        leader.release()
