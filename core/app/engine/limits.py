"""The daily limit per channel (voice included) and the overflow queue.

The counter is raised by one SQL statement that refuses to go past the limit, so two workers can never overshoot.
Shadow (dry-run) sends are counted apart from real ones."""

from datetime import date
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EngineCounter, ReminderEvent, ReminderQueue

TAKE = text(
    """
    insert into engine_counters (day, channel, shadow, count) values (:day, :channel, :shadow, 1)
    on conflict (day, channel, shadow) do update set count = engine_counters.count + 1
    where engine_counters.count < :limit
    returning count
    """
)
FIRST = -100_000  # waiting rows are released ahead of every new row


def take_slot(session: Session, channel: str, day: date, limit: int, *, shadow: bool) -> bool:
    """One send on this channel today, if the limit allows it. Committed at once so a crash cannot lose the count."""
    got = session.execute(TAKE, {"day": day, "channel": channel, "shadow": shadow, "limit": limit}).first()
    session.commit()
    return got is not None and got[0] <= limit


def used_today(session: Session, day: date, *, shadow: bool) -> dict[str, int]:
    rows = session.scalars(
        select(EngineCounter).where(EngineCounter.day == day, EngineCounter.shadow == shadow)
    )
    return {r.channel: r.count for r in rows}


def claim_for_send(session: Session, row: ReminderQueue, settings: Settings, day: date) -> bool:
    """Takes a slot for a PENDING row and marks it PROCESSING; over the limit it waits (WAITING_QUOTA) instead.

    The row is read again before and after: the queue is also rebuilt when AR approves or removes an approval, so what
    this session remembers may be old. A row that changed is left for the next run."""
    session.refresh(row)
    if row.status != "PENDING":
        return False
    channel, shadow = row.channel or "", row.shadow
    got = take_slot(session, channel, day, settings.engine_daily_limit, shadow=shadow)
    session.refresh(row, with_for_update=True)
    if row.status != "PENDING" or (row.channel or "") != channel or row.shadow != shadow:
        session.commit()  # frees the row
        return False
    if not got:
        row.status, row.reason_code, row.reason = (
            "WAITING_QUOTA",
            "DAILY_LIMIT",
            f"{channel} limit for {day} reached",
        )
        session.add(
            ReminderEvent(
                queue_id=row.id, event="STATUS_CHANGED", reason_code="DAILY_LIMIT", detail=_why(row, day)
            )
        )
        session.commit()
        return False
    from datetime import UTC, datetime

    row.status, row.claimed_at, row.reason_code, row.reason = "PROCESSING", datetime.now(UTC), None, None
    session.commit()
    return True


def _why(row: ReminderQueue, day: date) -> dict[str, Any]:
    return {"from": "PENDING", "to": "WAITING_QUOTA", "channel": row.channel, "day": day.isoformat()}


def release_quota_waiters(session: Session) -> int:
    """The next morning: every WAITING_QUOTA row goes back to PENDING, ahead of the new rows."""
    rows = session.scalars(
        select(ReminderQueue).where(ReminderQueue.status == "WAITING_QUOTA", ReminderQueue.manual.is_(False))
    ).all()
    for r in rows:
        r.status, r.reason_code, r.reason, r.priority = "PENDING", None, None, FIRST + r.priority
        session.add(
            ReminderEvent(queue_id=r.id, event="STATUS_CHANGED", reason_code="QUOTA_RELEASED", detail={})
        )
    session.commit()
    return len(rows)
