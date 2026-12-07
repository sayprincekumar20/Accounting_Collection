import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ACTIVE_JOB_STATUSES, JobStatus, VerificationJob
from app.schemas import JobCreate
from app.services.audit import record_event

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=30)   # a click finds an unfinished job this idle: new check

# Which task continues a job, by status (recovery after a restart / lost message).
STAGE_OF = {JobStatus.QUEUED: "collect", JobStatus.COLLECTING: "collect",
            JobStatus.COLLECTED: "read", JobStatus.READING: "read",
            JobStatus.EXTRACTING: "extract"}


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def last_activity(job: VerificationJob) -> datetime | None:
    times = [t for t in (_aware(job.created_at), _aware(job.updated_at),
                         _aware(job.heartbeat_at)) if t is not None]
    return max(times) if times else None


def idle_for(job: VerificationJob, now: datetime | None = None) -> timedelta:
    last = last_activity(job)
    return ((now or datetime.now(UTC)) - last) if last else timedelta(0)


def find_active_job(db: Session, account_id: str) -> VerificationJob | None:
    """The Account's running job. One that made no progress for 30 minutes and that no worker
    holds (lost message, crashed worker) is closed as timed out, so the next click starts a
    new verification."""
    job = db.scalar(
        select(VerificationJob).where(
            VerificationJob.account_id == account_id,
            VerificationJob.status.in_([s.value for s in ACTIVE_JOB_STATUSES]),
        )
    )
    if job is not None and _is_stale(job):
        time_out(db, job)
        return None
    return job


def _is_stale(job: VerificationJob, now: datetime | None = None) -> bool:
    from app.services.liveness import is_locked
    return idle_for(job, now) > STALE_AFTER and not is_locked(job.id)


def recover_jobs(db: Session, enqueue_stage, now: datetime | None = None,
                 settings=None) -> dict:
    """Scheduler: unfinished jobs that made no progress for JOB_RECOVER_AFTER_MINUTES and that
    no worker holds are queued again at the step they stopped at (safe: every step checks the
    job status and takes the job lock, so a duplicate does nothing). After JOB_MAX_RECOVERIES
    re-queues, or JOB_MAX_MINUTES without progress, the job is closed as failed.
    While the queue still has waiting tasks, jobs are not re-queued (they may simply be waiting)."""
    from app.services.liveness import is_locked, queue_length
    s = settings or get_settings()
    now = now or datetime.now(UTC)
    recover_after = timedelta(minutes=s.job_recover_after_minutes)
    give_up_after = timedelta(minutes=s.job_max_minutes)
    backlog = queue_length() or 0
    done = {"requeued": 0, "failed": 0, "busy": 0, "waiting": 0}
    jobs = db.scalars(select(VerificationJob).where(
        VerificationJob.status.in_([st.value for st in ACTIVE_JOB_STATUSES]))).all()
    for job in jobs:
        idle = idle_for(job, now)
        if idle <= recover_after:
            continue
        if is_locked(job.id):
            done["busy"] += 1
            continue
        if idle > give_up_after or (job.recoveries or 0) >= s.job_max_recoveries:
            time_out(db, job, f"Stopped: no progress for {int(idle.total_seconds() // 60)} "
                              f"minutes after {job.recoveries or 0} recovery attempt(s)")
            done["failed"] += 1
            continue
        if backlog > 0:
            done["waiting"] += 1
            continue
        stage = STAGE_OF.get(JobStatus(job.status))
        job.recoveries = (job.recoveries or 0) + 1
        job.heartbeat_at = now
        record_event(db, "JOB_RECOVERED", f"Re-queued at step {stage} after "
                     f"{int(idle.total_seconds() // 60)} minutes without progress", job.id,
                     {"stage": stage, "attempt": job.recoveries, "status": job.status})
        db.commit()
        log.warning("Job re-queued at %s (attempt %d)", stage, job.recoveries,
                    extra={"job_id": str(job.id), "account_id": job.account_id,
                           "event": "JOB_RECOVERED"})
        enqueue_stage(stage, str(job.id))
        done["requeued"] += 1
    db.commit()
    return done


def close_stale_jobs(db: Session, now: datetime | None = None) -> int:
    """Close every unfinished job idle for longer than STALE_AFTER that no worker holds
    (kept for tools/tests; the scheduler uses recover_jobs)."""
    jobs = db.scalars(select(VerificationJob).where(
        VerificationJob.status.in_([s.value for s in ACTIVE_JOB_STATUSES]))).all()
    stale = [j for j in jobs if _is_stale(j, now)]
    for job in stale:
        time_out(db, job)
    db.commit()
    return len(stale)


def time_out(db: Session, job: VerificationJob, reason: str | None = None) -> None:
    """Close a job that stopped making progress (lost from the queue after a restart, a worker
    that died): Failed with a reason and a problem review, so the account can be checked again."""
    job.status = JobStatus.FAILED
    job.error = reason or "Timed out: no progress for 30 minutes"
    job.completed_at = datetime.now(UTC)
    record_event(db, "JOB_TIMED_OUT", job.error, job.id)
    db.flush()
    try:
        from app.review.engine import create_problem_review
        if get_settings().engine_reviews:
            create_problem_review(db, job, "Failed", job.error)
    except Exception:  # noqa: BLE001 - never block a new verification
        log.exception("Problem review for timed-out job %s not created", job.id)


def create_or_get_active_job(db: Session, req: JobCreate) -> tuple[VerificationJob, bool]:
    """Return (job, created). A second click while a job is running returns the same job."""
    existing = find_active_job(db, req.account_id)
    if existing:
        return existing, False

    who = req.requested_by
    job = VerificationJob(
        id=uuid.uuid4(),
        account_id=req.account_id,
        customer_number=req.customer_number,
        reason=req.reason,
        source=req.source,
        reported_document_status=req.document_status,
        reported_attachment_count=req.attachment_count,
        requested_by_user_id=who.id if who else None,
        requested_by_email=who.email if who else None,
        requested_at=req.requested_at,
        button_data={k: v for k, v in (("account", req.account),
                                       ("attachments", req.attachments),
                                       ("notes", req.notes),
                                       ("contacts", req.contacts)) if v is not None} or None,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        # Lost a race with a simultaneous request; the unique index kept us safe.
        db.rollback()
        existing = find_active_job(db, req.account_id)
        if existing:
            return existing, False
        raise
    record_event(db, "JOB_CREATED", "Verification requested", job.id,
                 req.model_dump(mode="json",
                                exclude={"account_id", "account", "attachments", "notes"})
                 | {"sent_by_button": sorted(k for k, v in (("account", req.account),
                                                            ("attachments", req.attachments),
                                                            ("notes", req.notes)) if v)})
    db.commit()
    return job, True
