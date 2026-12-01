"""Live progress of verifications for the dashboard: the checks running now, and those that
finished in the last minute or so (so the bar can reach 100% before it settles into the list)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_JOB_STATUSES, JobStatus, Review, VerificationJob

# stage -> (label, percent when the stage starts, percent when the next stage starts)
STAGES = {
    JobStatus.QUEUED: ("Waiting to start", 3, 10),
    JobStatus.COLLECTING: ("Downloading the documents from Zoho", 10, 25),
    JobStatus.COLLECTED: ("Preparing to read", 25, 30),
    JobStatus.READING: ("Reading the pages (OCR)", 30, 62),
    JobStatus.READ: ("Pages read", 62, 66),
    JobStatus.EXTRACTING: ("AI is reading the values", 66, 92),
    JobStatus.EXTRACTED: ("Checking the documents against each other", 92, 97),
    JobStatus.ASSESSED: ("Done", 100, 100),
    JobStatus.NO_DOCUMENTS: ("No readable documents", 100, 100),
    JobStatus.FAILED: ("Could not be completed", 100, 100),
}
RECENT = timedelta(seconds=90)


def _name(job: VerificationJob) -> str:
    snap = job.account_snapshot or {}
    sent = (job.button_data or {}).get("account") or {}
    return (snap.get("Account_Name") or sent.get("Account_Name") or job.customer_number
            or job.account_id)


def _view(job: VerificationJob, review: Review | None) -> dict:
    status = JobStatus(job.status)
    label, start, end = STAGES.get(status, (str(job.status), 3, 10))
    finished = status not in ACTIVE_JOB_STATUSES
    return {
        "job_id": str(job.id), "account_id": job.account_id, "account_name": _name(job),
        "customer_number": (job.account_snapshot or {}).get("Inventory_Customer_Number")
        or job.customer_number,
        "requested_by": job.requested_by_email, "source": job.source,
        "stage": status.value, "label": label, "percent": start, "next_percent": end,
        "finished": finished,
        "outcome": ("ok" if status == JobStatus.ASSESSED else
                    "no_documents" if status == JobStatus.NO_DOCUMENTS else
                    "failed" if status == JobStatus.FAILED else None),
        "documents": job.documents_found or None,
        "started_at": job.created_at.isoformat() if job.created_at else None,
        "stage_since": (job.updated_at or job.created_at).isoformat()
        if (job.updated_at or job.created_at) else None,
        "review_id": str(review.id) if review else None,
        "review_number": f"DV-{review.number}" if review else None,
    }


def running_and_recent(db: Session, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    since = now - RECENT
    jobs = db.scalars(select(VerificationJob).where(or_(
        VerificationJob.status.in_([s.value for s in ACTIVE_JOB_STATUSES]),
        VerificationJob.updated_at >= since)).order_by(VerificationJob.created_at.desc())
        .limit(50)).all()
    out = []
    for job in jobs:
        status = JobStatus(job.status)
        if status in ACTIVE_JOB_STATUSES or status in (
                JobStatus.ASSESSED, JobStatus.NO_DOCUMENTS, JobStatus.FAILED):
            review = db.scalar(select(Review).where(Review.job_id == job.id))
            out.append(_view(job, review))
    return out
