"""Right after AR approves: bring this week's queue up to date at once, instead of at the next 5-minute build
(Prince, 22 Dec 2026). Same rules as the scheduled build, and it sends nothing: the release and voice jobs still
decide when, on the planned day and within the sending hours."""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.queue_builder import build_cycle
from app.models import FeatureSwitch, ReminderQueue

SATURDAY = 5
NOT_LISTED = "NOT_LISTED"


def refresh_after_approval(
    session: Session, settings: Settings, client_ids: list[str], now: datetime | None = None
) -> dict[str, Any]:
    """{built, why, clients}: where each of these clients stands in the queue now."""
    now = now or datetime.now(UTC)
    switch = session.get(FeatureSwitch, "wave4.reminders")
    mode = switch.mode if switch else "missing"
    if mode not in ("shadow", "core"):
        return {"built": False, "why": "ENGINE_OFF", "clients": []}
    if now.astimezone(ZoneInfo("Asia/Manila")).weekday() >= SATURDAY:
        # A weekend approval is for the week that starts on Monday, whose queue does not exist yet.
        return {"built": False, "why": "WEEKEND", "clients": []}
    out = build_cycle(session, settings, now, shadow=mode != "core", dry_run=False)
    keys = {cid: out["companies"].get(cid.split("___")[0].strip().lower(), []) for cid in client_ids}
    rows: dict[str, list[ReminderQueue]] = {}
    for r in session.scalars(
        select(ReminderQueue)
        .where(
            ReminderQueue.cycle_id == out["cycle_id"],
            ReminderQueue.manual.is_(False),
            ReminderQueue.status != "STALE",
            ReminderQueue.group_key.in_({k for ks in keys.values() for k in ks}),
        )
        .order_by(ReminderQueue.id)
    ):
        rows.setdefault(r.group_key, []).append(r)
    clients = [_where(cid, [r for k in ks for r in rows.get(k, [])]) for cid, ks in keys.items()]
    return {"built": True, "why": "", "clients": clients}


def _where(client_id: str, rows: list[ReminderQueue]) -> dict[str, Any]:
    if not rows:
        return {"client_id": client_id, "status": NOT_LISTED, "reason": "", "planned_day": None, "kinds": []}
    # The text and the call are decided together; once one was sent, the one still ahead says more.
    row = next((r for r in rows if r.status in ("PENDING", "WAITING_SCHEDULE")), rows[0])
    return {
        "client_id": client_id,
        "status": row.status,
        "reason": row.reason or "",
        "planned_day": row.planned_day.isoformat() if row.planned_day else None,
        "kinds": [r.kind for r in rows],
    }
