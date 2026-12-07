"""Background scheduler: python -m app.tools.scheduler

- every REVIEW_APPLY_INTERVAL_SECONDS: apply reviews approved in Zoho to their Accounts
- every POLL_INTERVAL_SECONDS (only if REQUEST_POLLING=true): pull-mode Verify Account requests
- every minute: re-queue stuck verification jobs (no progress, no worker holding them)
- every 2 minutes: worker ping, alert emails (batch finished / failing, worker down)
- daily: delete execution logs older than LOG_RETENTION_DAYS
The API process watches this scheduler's heartbeat and emails when it stops.

Runs as the "scheduler" service in docker-compose. Only the engine calls Zoho; Zoho never
needs to reach the engine for these.
"""

import logging
import sys
import time
from datetime import datetime

from app.api.deps import get_enqueuer
from app.config import get_settings
from app.db.session import session_scope
from app.logging import setup_logging
from app.notify.events import check_expiry, notify_applied_reviews, scan_for_new_files
from app.notify.notifier import MANILA, Notifier
from app.review.engine import purge_old_review_images
from app.services.request_poller import poll_once
from app.services.review_applier import apply_approved
from app.storage.base import build_storage
from app.zoho.factory import get_zoho_client

log = logging.getLogger("app.scheduler")


def run_due(now: float, last: dict, settings, client, enqueue, notifier=None) -> None:
    if settings.apply_approved_reviews and \
            now - last.get("reviews", 0) >= settings.review_apply_interval_seconds:
        last["reviews"] = now
        with session_scope() as db:
            done = apply_approved(db, client, settings)
        if done:
            log.info("Applied %d approved review(s)", len(done))
    if notifier and notifier.enabled and settings.notify_reviews and \
            settings.create_review_records and \
            now - last.get("review_notes", 0) >= settings.review_apply_interval_seconds:
        last["review_notes"] = now
        with session_scope() as db:
            notify_applied_reviews(db, client, notifier)
    manila = datetime.now(MANILA)
    if notifier and notifier.enabled and manila.hour >= settings.expiry_check_hour and \
            last.get("expiry_day") != manila.date():
        last["expiry_day"] = manila.date()
        with session_scope() as db:
            done = check_expiry(db, client, notifier, settings, enqueue, manila.date())
        log.info("Expiry check: %s", done)
        if manila.weekday() == settings.new_file_scan_weekday:
            with session_scope() as db:
                log.info("Weekly new-file scan: %s",
                         scan_for_new_files(db, client, settings, enqueue, manila.date()))
    if now - last.get("stale_jobs", 0) >= 60:            # every minute: stuck jobs
        last["stale_jobs"] = now
        from app.services.jobs import recover_jobs
        from app.workers.tasks import enqueue_stage
        with session_scope() as db:
            done = recover_jobs(db, enqueue_stage)
        if done["requeued"] or done["failed"]:
            log.warning("Job recovery: %s", done, extra={"event": "JOB_RECOVERY"})
    if now - last.get("watch", 0) >= 120:                # every 2 minutes: health + alerts
        last["watch"] = now
        from app.services import alerts
        alerts.ping_worker(settings)
        alerts.watch_service("worker", "Verification worker", settings)
        with session_scope() as db:
            alerts.batch_alerts(db, settings)
            alerts.failed_jobs_alert(db, settings)
    if last.get("log_purge_day") != manila.date():       # daily: old execution logs
        last["log_purge_day"] = manila.date()
        from app.services.exec_logs import purge_old
        with session_scope() as db:
            purge_old(db, settings.log_retention_days)
    if now - last.get("batches", 0) >= 30:             # batch check: keep 2 accounts going
        last["batches"] = now
        from app.review.batches import advance
        with session_scope() as db:
            done = advance(db, enqueue)
        if done["started"]:
            log.info("Batch check: %s", done)
    if now - last.get("doc_requests", 0) >= 600:       # every 10 minutes
        last["doc_requests"] = now
        from app.notify.gmail import GmailClient
        from app.review.requests import follow_up
        with session_scope() as db:
            done = follow_up(db, GmailClient.from_settings(settings), enqueue)
        if any(done.values()):
            log.info("Document requests: %s", done)
    if settings.engine_reviews and last.get("purge_day") != manila.date():
        last["purge_day"] = manila.date()
        with session_scope() as db:
            purge_old_review_images(db, build_storage(settings), settings.review_image_days)
    if settings.request_polling and now - last.get("requests", 0) >= \
            settings.poll_interval_seconds:
        last["requests"] = now
        with session_scope() as db:
            poll_once(db, client, settings, enqueue)


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    setup_logging(settings.log_level, component="scheduler")
    client, enqueue = get_zoho_client(), get_enqueuer()
    notifier = Notifier.from_settings(settings)
    log.info("Scheduler started: approved reviews every %ss (%s), requests every %ss (%s)",
             settings.review_apply_interval_seconds,
             "on" if settings.apply_approved_reviews else "off",
             settings.poll_interval_seconds, "on" if settings.request_polling else "off")
    last: dict = {}
    once = bool(argv) and "--once" in argv
    while True:
        from app.services.liveness import service_beat
        service_beat("scheduler")
        try:
            run_due(time.monotonic() + (10**9 if once else 0), last, settings, client, enqueue,
                    notifier)
        except Exception:  # noqa: BLE001 - keep running after unexpected errors
            log.exception("Scheduler round failed")
        if once:
            return 0
        time.sleep(10)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
