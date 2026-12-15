"""Silence watch (detection only). A text nobody answered for 3 days becomes a to-do for AR; after 6 days it is urgent.

The old n8n flow (12_Proactive_Followup_Check) was never switched on and wrote an AI e-mail itself. The engine sends nothing
here: a person decides how to follow up. Shadow rows are ignored."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.engine.alerts import raise_alert, resolve_missing
from app.models import ClientMessage, Promise, ReminderQueue

LOOKBACK_DAYS = 14


def detect_silence(session: Session, now: datetime) -> dict[str, Any]:
    today: date = now.astimezone(ZoneInfo("Asia/Manila")).date()
    rows = session.scalars(
        select(ReminderQueue).where(
            ReminderQueue.kind == "TEXT",
            ReminderQueue.shadow.is_(False),
            ReminderQueue.manual.is_(False),
            ReminderQueue.status.in_(("SENT", "DELIVERED")),
            ReminderQueue.sent_at <= now - timedelta(days=3),
            ReminderQueue.sent_at >= now - timedelta(days=LOOKBACK_DAYS),
        )
    ).all()
    promised = {
        p.company_key
        for p in session.scalars(
            select(Promise).where(Promise.status == "open", Promise.promise_date >= today)
        )
    }
    keys: set[str] = set()
    follow = silent = 0
    for r in rows:
        if (r.parent_key or "") in promised:
            continue
        match = [ClientMessage.company_key == (r.parent_key or "")]
        if r.old_client_id:
            match.append(ClientMessage.client_id == r.old_client_id)
        replied = session.scalar(
            select(ClientMessage.id)
            .where(ClientMessage.direction == "in", ClientMessage.occurred_at > r.sent_at, or_(*match))
            .limit(1)
        )
        if replied:
            continue
        days = (now - r.sent_at).days
        payer = str((r.invoice_snapshot or {}).get("payer") or r.parent_key)
        urgent = days >= 6
        key = f"followup:{r.id}"
        keys.add(key)
        silent, follow = silent + urgent, follow + (not urgent)
        raise_alert(
            session, key=key, severity="urgent" if urgent else "warning", category="followup",
            title=f"{payer}: no reply for {days} days" + (" - call by hand" if urgent else " - follow up"),
            detail=f"The {r.channel} reminder was sent {days} days ago and the client has not answered. Nothing was sent automatically.",
            affected=payer, fix="Follow up by phone or message.", reopen=False,
        )  # fmt: skip
    resolve_missing(session, "followup", keys)
    session.commit()
    return {"followup": follow, "silent": silent}
