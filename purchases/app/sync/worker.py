"""Background worker for the webhook queue (EVENTS_WORKER_ENABLED). One at a time across processes (advisory lock)."""

import datetime as dt
import logging
import threading

from sqlalchemy import text

from app.config import get_settings
from app.db import _session_factory
from app.gate import get_gate, sweep_call_cap
from app.sync.events import process_due
from app.zoho_books import ZohoBooksClient, ZohoBooksError

log = logging.getLogger(__name__)
LOCK_KEY = 74011  # pg advisory lock id for the purchases events worker


def run_once() -> dict | None:
    s = get_settings()
    with _session_factory()() as session:
        if not session.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            return None
        try:
            client = ZohoBooksClient(s, get_gate())
            return process_due(session, client, s.zoho_org_id)
        finally:
            session.rollback()
            session.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            session.commit()


def start(stop: threading.Event) -> threading.Thread:
    seconds = max(5, get_settings().events_worker_seconds)

    def loop() -> None:
        while not stop.wait(seconds):
            try:
                result = run_once()
                if result and result["events"]:
                    log.info("purchases events: %s", result)
            except ZohoBooksError as exc:
                log.warning("purchases events: %s", str(exc)[:200])
            except Exception:
                log.exception("purchases events worker error")

    t = threading.Thread(target=loop, name="purchases-events", daemon=True)
    t.start()
    return t


SCHEDULE_LOCK_KEY = 74012  # pg advisory lock id for the nightly / weekly runs
# Tried tonight already (kind, module, Manila date): a failed module is not retried every few minutes, and a used-up
# budget stops the night. Kept in memory: a restart may try once more, which is harmless.
_tried: set[tuple[str, str, str]] = set()


def run_schedule_once(now: dt.datetime | None = None) -> list[dict] | None:
    from app.sync import scheduled

    s = get_settings()
    now = now or dt.datetime.now(dt.UTC)
    tonight = now.astimezone(scheduled.MANILA).date().isoformat()
    with _session_factory()() as session:
        if not session.execute(text("select pg_try_advisory_lock(:k)"), {"k": SCHEDULE_LOCK_KEY}).scalar():
            return None
        try:
            if ("budget", "*", tonight) in _tried:
                return []
            weekly_due, nightly_due = scheduled.due(session, now, s.nightly_hour, s.weekly_day)
            weekly_due = [m for m in weekly_due if ("weekly", m, tonight) not in _tried]
            nightly_due = [m for m in nightly_due if ("nightly", m, tonight) not in _tried]
            if not weekly_due and not nightly_due:
                return []
            client = ZohoBooksClient(s, get_gate())
            out: list[dict] = []
            for kind, modules in (("weekly", weekly_due), ("nightly", nightly_due)):
                if not modules:
                    continue
                days = s.deletion_check_days if kind == "weekly" else s.catchup_days
                fn = scheduled.weekly if kind == "weekly" else scheduled.nightly
                results = fn(session, client, s.zoho_org_id, "schedule", days, tuple(modules), sweep_call_cap)
                for r in results:
                    _tried.add((kind, r["module"], tonight))
                    if r["status"] == "paused":
                        _tried.add(("budget", "*", tonight))
                out += results
                if ("budget", "*", tonight) in _tried:
                    break
            return out
        finally:
            session.rollback()
            session.execute(text("select pg_advisory_unlock(:k)"), {"k": SCHEDULE_LOCK_KEY})
            session.commit()


def start_schedule(stop: threading.Event) -> threading.Thread:
    seconds = 300  # look every 5 minutes; the runs themselves happen only in the night window

    def loop() -> None:
        while not stop.wait(seconds):
            try:
                result = run_schedule_once()
                if result:
                    log.info("purchases scheduled runs: %s", result)
            except Exception:
                log.exception("purchases schedule error")

    t = threading.Thread(target=loop, name="purchases-schedule", daemon=True)
    t.start()
    return t
