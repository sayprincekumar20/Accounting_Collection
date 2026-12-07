"""An escalation means a person at AR now has the client. Any escalation raised this cycle (open or already handled) pauses the
client's remaining reminders until the next cycle, as the n8n ar_handoff did. Read-only: this only answers who is paused."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.approvals import company_key
from app.domain.cycle import cycle_start
from app.models import Escalation

REASON = "AR already has this client this cycle (escalated): reminders paused"


def escalated_keys(session: Session, now: datetime) -> set[str]:
    return set(
        session.scalars(select(Escalation.company_key).where(Escalation.created_at >= cycle_start(now)))
    )


def is_escalated(session: Session, now: datetime, *, parent_key: str | None, client_id: str | None) -> bool:
    keys = {(parent_key or "").strip().lower(), company_key(client_id or "")} - {""}
    return bool(keys & escalated_keys(session, now))
