"""Broken-promise recheck. A promise whose date has passed is checked against the backend's synced invoices (read-only):
still open -> broken, an alert for AR, and reminders resume by themselves (only an open promise pauses them);
nothing open any more -> kept, silently."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import Settings
from app.engine.alerts import raise_alert
from app.engine.source import load_inputs
from app.models import Promise


def recheck_promises(session: Session, settings: Settings, now: datetime) -> dict[str, Any]:
    today = now.astimezone(ZoneInfo("Asia/Manila")).date()
    due = session.scalars(select(Promise).where(Promise.status == "open", Promise.promise_date < today)).all()
    if not due:
        return {"checked": 0, "broken": 0, "kept": 0}
    invoices, _, _ = load_inputs(session, settings, today.isoformat())
    owed: dict[str, float] = {}
    for i in invoices:
        if i.rule_due_date and i.rule_due_date < today.isoformat():
            owed[i.old_company_key] = owed.get(i.old_company_key, 0.0) + i.balance
    broken = kept = 0
    for p in due:
        balance = owed.get(p.company_key, 0.0)
        p.status = "broken" if balance > 0 else "kept"
        audit.record(
            session, actor="engine", action="promise.recheck", subject_type="promise", subject_id=str(p.id),
            detail={"result": p.status, "balance": balance},
        )  # fmt: skip
        if balance > 0:
            broken += 1
            raise_alert(
                session, key=f"promise:{p.id}", severity="warning", category="promise",
                title=f"Broken payment promise: {p.company_key.title()}",
                detail=f"The promised date {p.promise_date} has passed and the balance is still outstanding: PHP {balance:,.2f}. Reminders resume automatically.",
                affected=p.company_key.title(), fix="Contact the client.", reopen=False,
            )  # fmt: skip
        else:
            kept += 1
    session.commit()
    return {"checked": len(due), "broken": broken, "kept": kept}
