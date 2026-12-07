"""Operational alert emails (ALERT_EMAILS) for real problems only: batch failure rate, many
failed checks, scheduler / worker down and back (batch finished: only with
ALERT_BATCH_COMPLETED=true). Each alert is sent once (dedupe in the notifications
table, or per outage in Redis). Never raises: a failed alert is logged."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import BatchItem, BatchRun, JobStatus, VerificationJob
from app.notify.notifier import already_sent, mark_sent
from app.services import liveness

log = logging.getLogger(__name__)


def recipients(settings) -> list[str]:
    return [e.strip() for e in (settings.alert_emails or "").replace(";", ",").split(",")
            if "@" in e]


def _mailer(settings):
    from app.notify.gmail import GmailClient
    return GmailClient.from_settings(settings)


def send(db: Session | None, settings, key: str | None, subject: str, text: str,
         mailer=None) -> bool:
    """Email the alert once per key. Logged as a WARNING either way (dashboard Logs)."""
    log.warning("ALERT: %s", subject, extra={"event": "ALERT"})
    if db is not None and key and already_sent(db, "alert", key):
        return False
    to = recipients(settings)
    mailer = mailer if mailer is not None else _mailer(settings)
    ok = False
    if to and mailer is not None:
        try:
            ok = bool(mailer.send(to, [], f"[Document Verification] {subject}", text, None))
        except Exception:  # noqa: BLE001
            log.exception("Alert email failed: %s", subject)
    elif not to:
        log.info("No ALERT_EMAILS configured; alert only logged")
    if db is not None and key:
        mark_sent(db, "alert", key, None, {"subject": subject, "emailed": ok})
        db.commit()
    return ok


def _link(settings, path: str) -> str:
    base = (settings.dashboard_url or "").rstrip("/")
    return f"\n\nOpen: {base}{path}" if base else ""


def batch_alerts(db: Session, settings, mailer=None, now: datetime | None = None) -> int:
    """Batch finished (summary) and high failure rate (once per batch)."""
    now = now or datetime.now(UTC)
    sent = 0
    batches = db.scalars(select(BatchRun).where(
        (BatchRun.status != "Completed") | (BatchRun.completed_at >= now - timedelta(days=2))))
    for b in batches:
        items = db.scalars(select(BatchItem).where(BatchItem.batch_id == b.id)).all()
        counts: dict[str, int] = {}
        for i in items:
            counts[i.status] = counts.get(i.status, 0) + 1
        finished = sum(counts.get(s, 0) for s in ("Done", "No documents", "Failed"))
        failed = counts.get("Failed", 0)
        status = f", {b.customer_status}" if b.customer_status else ""
        name = f"Batch {b.number} ({b.channel}{status})"
        lines = "\n".join(f"  {k}: {v}" for k, v in sorted(counts.items()))
        if (finished >= settings.alert_failure_min_checks
                and failed / max(finished, 1) >= settings.alert_failure_rate):
            if send(db, settings, f"batch-failures|{b.id}",
                    f"{name}: {failed} of {finished} checks failed",
                    f"{name} has a high failure rate: {failed} of {finished} finished checks "
                    f"failed ({failed * 100 // max(finished, 1)}%).\n\nAccounts so far:\n{lines}"
                    "\n\nOpen the batch, look at the Failed rows and their reasons; use Retry "
                    "after the cause is fixed. Pause the batch if Zoho or the AI service is "
                    "down." + _link(settings, f"/verification/batches/{b.id}"), mailer):
                sent += 1
        if (settings.alert_batch_completed and b.status == "Completed"
                and not already_sent(db, "alert", f"batch-done|{b.id}")):
            took = ""
            if b.completed_at and b.created_at:
                end, start = (t if t.tzinfo else t.replace(tzinfo=UTC)
                              for t in (b.completed_at, b.created_at))
                took = f" in {int((end - start).total_seconds() // 60)} minutes"
            if send(db, settings, f"batch-done|{b.id}", f"{name} completed",
                    f"{name} completed{took}.\n\nAccounts:\n{lines}"
                    + _link(settings, f"/verification/batches/{b.id}"), mailer):
                sent += 1
    return sent


def failed_jobs_alert(db: Session, settings, mailer=None, now: datetime | None = None) -> bool:
    """Many checks (any source) failed in the last hour."""
    now = now or datetime.now(UTC)
    n = db.scalar(select(func.count()).select_from(VerificationJob).where(
        VerificationJob.status == JobStatus.FAILED,
        VerificationJob.completed_at >= now - timedelta(hours=1))) or 0
    if n < settings.alert_failed_jobs_per_hour:
        return False
    errors = db.scalars(select(VerificationJob.error).where(
        VerificationJob.status == JobStatus.FAILED,
        VerificationJob.completed_at >= now - timedelta(hours=1)).limit(10)).all()
    sample = "\n".join(f"  - {(e or '')[:200]}" for e in errors)
    return send(db, settings, f"failed-jobs|{now:%Y-%m-%dT%H}",
                f"{n} verifications failed in the last hour",
                f"{n} verifications failed in the last hour. Recent reasons:\n{sample}"
                + _link(settings, "/verification/logs"), mailer)


def watch_service(name: str, label: str, settings, mailer=None,
                  now: datetime | None = None) -> str:
    """'down' alert once per outage, 'back' when it beats again. Returns ok/down/back/unknown."""
    r = liveness.redis_client()
    if r is None:
        return "unknown"
    now = now or datetime.now(UTC)
    last, _ = liveness.service_last_beat(name)
    if last is None:
        return "unknown"            # never seen yet (first start): no alert
    limit = timedelta(minutes=settings.alert_service_down_minutes)
    key = f"dv:outage:{name}"
    try:
        if now - last > limit:
            if r.set(key, last.isoformat(), nx=True, ex=30 * 86400):
                send(None, settings, None, f"{label} is not running",
                     f"The {label.lower()} has not reported since {last:%Y-%m-%d %H:%M} UTC "
                     f"({int((now - last).total_seconds() // 60)} minutes).\n\n"
                     + ("Without it: batches do not advance, stuck checks are not recovered, "
                        "expiry reminders and document-request follow-ups stop."
                        if name == "scheduler" else
                        "Without it no verification runs: Verify Account clicks and batches "
                        "wait in the queue.")
                     + "\n\nCheck the service in Dokploy (logs, restart).", mailer)
            return "down"
        if r.get(key):
            r.delete(key)
            send(None, settings, None, f"{label} is running again",
                 f"The {label.lower()} is reporting again (last beat {last:%H:%M} UTC).", mailer)
            return "back"
    except Exception:  # noqa: BLE001
        log.exception("Service watch failed for %s", name)
        return "unknown"
    return "ok"


def ping_worker(settings) -> bool:
    """Scheduler: ask the Celery worker (control ping, answered even while busy)."""
    try:
        from app.workers.celery_app import celery_app
        replies = celery_app.control.ping(timeout=3) or []
    except Exception as exc:  # noqa: BLE001
        log.warning("Worker ping failed: %s", exc)
        return False
    if replies:
        liveness.service_beat("worker", f"{len(replies)} worker(s)")
    return bool(replies)
