"""Friday close-out: say exactly who was not reached this cycle, then stop. Nothing is retried after this.

Unsent rows are marked EXPIRED so no job can pick them up again; the next cycle starts fresh on Wednesday."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.alerts import raise_alert
from app.models import EngineCycle, ReminderEvent, ReminderQueue

TEXT_UNSENT = ("WAITING_QUOTA", "PENDING", "WAITING_SCHEDULE")
CALL_UNCALLED = ("PENDING", "WAITING_SCHEDULE")
CAP = 20


def _name(r: ReminderQueue) -> str:
    return str((r.invoice_snapshot or {}).get("payer") or r.parent_key or r.group_key)


def closeout_message(lists: dict[str, list[str]]) -> str:
    def section(title: str, names: list[str]) -> str:
        if not names:
            return ""
        more = f"\n...and {len(names) - CAP} more" if len(names) > CAP else ""
        return f"\n{title} ({len(names)}):\n" + "\n".join(f"- {n}" for n in names[:CAP]) + more

    total = sum(len(v) for v in lists.values())
    if not total:
        return "Every client received their reminder and every eligible client was called. The next cycle starts Wednesday."
    return (
        section("Reminder text NOT sent", lists["text_unsent"])
        + section("Reminder text failed", lists["text_failed"])
        + section("Not called by Grace", lists["not_called"])
        + section("Called but not reached", lists["not_reached"])
        + "\n\nThese will NOT be retried automatically. The next cycle starts fresh on Wednesday."
    )


def close_cycle(session: Session, now: datetime) -> dict[str, Any]:
    cycle = session.scalar(
        select(EngineCycle)
        .where(EngineCycle.start_at <= now, EngineCycle.end_at > now, EngineCycle.closed_at.is_(None))
        .order_by(EngineCycle.start_at.desc())
    )
    if cycle is None:
        return {"skipped": "no open cycle"}
    rows = session.scalars(
        select(ReminderQueue).where(ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False))
    ).all()
    lists: dict[str, list[ReminderQueue]] = {
        "text_unsent": [],
        "text_failed": [],
        "not_called": [],
        "not_reached": [],
    }
    for r in rows:
        if r.kind == "TEXT" and r.status in TEXT_UNSENT:
            lists["text_unsent"].append(r)
        elif r.kind == "TEXT" and r.status == "FAILED":
            lists["text_failed"].append(r)
        elif r.kind == "CALL" and r.status in CALL_UNCALLED:
            lists["not_called"].append(r)
        elif r.kind == "CALL" and r.status == "CALL_NOT_REACHED":
            lists["not_reached"].append(r)
    for r in lists["text_unsent"] + lists["not_called"]:
        session.add(
            ReminderEvent(
                queue_id=r.id,
                event="STATUS_CHANGED",
                reason_code="CYCLE_CLOSED",
                detail={"from": r.status, "to": "EXPIRED"},
            )
        )
        r.status, r.reason_code, r.reason = "EXPIRED", "CYCLE_CLOSED", "cycle closed before this was sent"
    names = {k: sorted({_name(r) for r in v}) for k, v in lists.items()}
    total = sum(len(v) for v in names.values())
    shadow = bool(rows) and all(r.shadow for r in rows)
    raise_alert(
        session,
        key=f"closeout:{cycle.id}",
        severity="warning" if total else "info",
        category="close_out",
        title=(
            f"WEEKLY CYCLE CLOSED: {total} item(s) need manual follow-up"
            if total
            else "WEEKLY COLLECTION CYCLE COMPLETE"
        ),
        detail=("(shadow run, nothing was really sent)\n" if shadow else "") + closeout_message(names),
        fix="Follow up these clients by hand." if total else "",
    )
    cycle.status, cycle.closed_at = "closed", now
    session.commit()
    return {
        "cycle_id": cycle.id,
        "total": total,
        **{k: len(v) for k, v in names.items()},
    }
