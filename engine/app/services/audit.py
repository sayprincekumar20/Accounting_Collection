import logging
import uuid

from sqlalchemy.orm import Session

from app.db.models import AuditEvent

log = logging.getLogger("app.events")


def record_event(
    db: Session,
    event_type: str,
    message: str = "",
    job_id: uuid.UUID | None = None,
    payload: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(job_id=job_id, event_type=event_type, message=message, payload=payload)
    db.add(event)
    level = logging.WARNING if any(w in event_type for w in ("FAIL", "TIMED_OUT", "RECOVER")) \
        else logging.INFO
    extra = {"event": event_type[:60]}
    if job_id is not None:
        extra["job_id"] = str(job_id)
    batch = (payload or {}).get("batch_id") if isinstance(payload, dict) else None
    if batch:
        extra["batch_id"] = str(batch)
    log.log(level, "%s%s", event_type, f": {message}" if message else "", extra=extra)
    return event
