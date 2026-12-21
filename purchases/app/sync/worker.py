"""Background worker for the webhook queue (EVENTS_WORKER_ENABLED). One at a time across processes (advisory lock)."""

import logging
import threading

from sqlalchemy import text

from app.config import get_settings
from app.db import _session_factory
from app.gate import get_gate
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
