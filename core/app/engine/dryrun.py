"""The sender used in shadow mode: it writes what WOULD be sent and sends nothing. It imports no provider code."""

import hashlib
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import ReminderAttempt, ReminderEvent


class DryRunSender:
    def send(self, session: Session, *, queue_id: int, channel: str, text: str) -> ReminderAttempt:
        now = datetime.now(UTC)
        attempt = ReminderAttempt(
            queue_id=queue_id,
            channel=channel,
            provider="dryrun",
            started_at=now,
            finished_at=now,
            outcome="DRY_RUN",
            message_text=text,
            message_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            dry_run=True,
        )
        session.add(attempt)
        session.add(ReminderEvent(queue_id=queue_id, event="DRY_RUN_SENT", detail={"channel": channel}))
        session.commit()
        return attempt
