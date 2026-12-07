"""Execution logs (table execution_logs): search for the dashboard, health summary, retention."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_JOB_STATUSES, AuditEvent, ExecutionLog, JobStatus, VerificationJob
from app.services import liveness

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def _row(r: ExecutionLog) -> dict:
    return {"id": r.id, "at": r.created_at.isoformat() if r.created_at else None,
            "level": r.level, "component": r.component, "logger": r.logger, "event": r.event,
            "message": r.message, "job_id": r.job_id, "account_id": r.account_id,
            "batch_id": r.batch_id, "details": r.details}


def search(db: Session, *, level: str | None = None, min_level: str | None = None,
           component: str | None = None, event: str | None = None, q: str | None = None,
           job_id: str | None = None, account_id: str | None = None,
           batch_id: str | None = None, since: datetime | None = None,
           until: datetime | None = None, before_id: int | None = None,
           limit: int = 100) -> dict:
    """Newest first. Paging: pass the last row's id as before_id."""
    stmt = select(ExecutionLog)
    if level:
        stmt = stmt.where(ExecutionLog.level == level.upper())
    if min_level and min_level.upper() in LEVELS:
        stmt = stmt.where(ExecutionLog.level.in_(LEVELS[LEVELS.index(min_level.upper()):]))
    if component:
        stmt = stmt.where(ExecutionLog.component == component)
    if event:
        stmt = stmt.where(ExecutionLog.event == event)
    if job_id:
        stmt = stmt.where(ExecutionLog.job_id == job_id)
    if account_id:
        stmt = stmt.where(ExecutionLog.account_id == account_id)
    if batch_id:
        stmt = stmt.where(ExecutionLog.batch_id == batch_id)
    if since:
        stmt = stmt.where(ExecutionLog.created_at >= since)
    if until:
        stmt = stmt.where(ExecutionLog.created_at <= until)
    if before_id:
        stmt = stmt.where(ExecutionLog.id < before_id)
    if q:
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(or_(ExecutionLog.message.ilike(like), ExecutionLog.event.ilike(like),
                              ExecutionLog.job_id.ilike(like), ExecutionLog.account_id.ilike(like)))
    limit = max(1, min(int(limit or 100), 500))
    rows = db.scalars(stmt.order_by(ExecutionLog.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [_row(r) for r in rows],
            "next_before_id": rows[-1].id if more and rows else None}


def health(db: Session, settings, now: datetime | None = None) -> dict:
    """Live state for the dashboard's Logs tab."""
    from app.services.jobs import idle_for
    now = now or datetime.now(UTC)
    limit = timedelta(minutes=settings.alert_service_down_minutes)
    services = {}
    for name in ("scheduler", "worker"):
        last, info = liveness.service_last_beat(name)
        services[name] = {"last_beat": last.isoformat() if last else None, "info": info,
                          "ok": bool(last and now - last <= limit)}
    active = db.scalars(select(VerificationJob).where(
        VerificationJob.status.in_([s.value for s in ACTIVE_JOB_STATUSES]))).all()
    stuck_after = timedelta(minutes=settings.job_recover_after_minutes)
    day = now - timedelta(hours=24)

    def count(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0
    return {
        "services": services,
        "queue": liveness.queue_length(),
        "active_jobs": len(active),
        "stuck_jobs": sum(1 for j in active if idle_for(j, now) > stuck_after),
        "last_24h": {
            "finished": count(VerificationJob, VerificationJob.completed_at >= day),
            "failed": count(VerificationJob, VerificationJob.status == JobStatus.FAILED,
                            VerificationJob.completed_at >= day),
            "recovered": count(AuditEvent, AuditEvent.event_type == "JOB_RECOVERED",
                               AuditEvent.created_at >= day),
            "errors": count(ExecutionLog, ExecutionLog.level.in_(("ERROR", "CRITICAL")),
                            ExecutionLog.created_at >= day),
            "warnings": count(ExecutionLog, ExecutionLog.level == "WARNING",
                              ExecutionLog.created_at >= day),
            "workdrive_throttled": count(ExecutionLog,
                                         ExecutionLog.event == "WORKDRIVE_THROTTLED",
                                         ExecutionLog.created_at >= day),
        },
        "alerts_to": [e for e in (settings.alert_emails or "").replace(";", ",").split(",")
                      if "@" in e],
        "now": now.isoformat(),
    }


def purge_old(db: Session, days: int) -> int:
    cut = datetime.now(UTC) - timedelta(days=max(1, int(days)))
    n = db.execute(delete(ExecutionLog).where(ExecutionLog.created_at < cut)).rowcount or 0
    db.commit()
    return n
