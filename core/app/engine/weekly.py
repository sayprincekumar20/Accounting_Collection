"""Weekly report: one line per invoice of a cycle with its aging, what happened to the text and the call, promise and
escalation. Built on demand from the queue (frozen snapshots), so it matches what was sent."""

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Escalation, Promise, ReminderQueue

COLUMNS = [
    "Payer", "Branch", "Invoice", "Due date", "Days overdue", "Aging", "Open balance",
    "Text", "Call", "Promise date", "Escalation", "Explanation",
]  # fmt: skip


def _aging(days: int) -> str:
    if days <= 0:
        return "Current"
    return "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "91+"


def _outcome(r: ReminderQueue | None, none: str) -> str:
    if r is None:
        return none
    when = f" {r.sent_at.date().isoformat()}" if r.sent_at else ""
    why = f": {r.reason}" if r.reason else ""
    return f"{r.status} ({r.channel or 'no channel'}){when}{why}"


def weekly_rows(session: Session, cycle_id: int, today: date | None = None) -> list[dict[str, Any]]:
    today = today or datetime.now(ZoneInfo("Asia/Manila")).date()
    groups: dict[str, dict[str, ReminderQueue]] = {}
    for r in session.scalars(
        select(ReminderQueue)
        .where(ReminderQueue.cycle_id == cycle_id, ReminderQueue.manual.is_(False))
        .order_by(ReminderQueue.priority, ReminderQueue.id)
    ):
        groups.setdefault(r.group_key, {})[r.kind] = r
    promises = {p.company_key: p for p in session.scalars(select(Promise).where(Promise.status == "open"))}
    esc: dict[str, int] = {}
    for e in session.scalars(select(Escalation).where(Escalation.status != "resolved")):
        esc[e.company_key] = esc.get(e.company_key, 0) + 1
    out: list[dict[str, Any]] = []
    for kinds in groups.values():
        text, call = kinds.get("TEXT"), kinds.get("CALL")
        snap = next(
            (r.invoice_snapshot for r in (text, call) if r and (r.invoice_snapshot or {}).get("invoices")),
            None,
        )
        if not snap:
            continue
        key = (text or call).parent_key or ""
        promise = promises.get(key)
        for inv in snap["invoices"]:
            due = str(inv.get("rule_due_date") or inv.get("due_date") or "")
            try:
                days = (today - date.fromisoformat(due[:10])).days
            except ValueError:
                days = 0
            out.append(
                {
                    "Payer": snap.get("payer", ""), "Branch": inv.get("customer_name", ""), "Invoice": inv.get("number", ""),
                    "Due date": due[:10], "Days overdue": max(days, 0), "Aging": _aging(days),
                    "Open balance": float(inv.get("balance") or 0),
                    "Text": _outcome(text, "no text planned"), "Call": _outcome(call, "no call planned"),
                    "Promise date": promise.promise_date.isoformat() if promise else "",
                    "Escalation": f"{esc[key]} open" if esc.get(key) else "",
                    "Explanation": (f"OVERDUE by {days} day(s), due {due[:10]}. " if days > 0 else f"Not yet due ({due[:10]}). ")
                    + f"Text: {_outcome(text, 'none')}. Call: {_outcome(call, 'none')}.",
                }
            )  # fmt: skip
    return out
