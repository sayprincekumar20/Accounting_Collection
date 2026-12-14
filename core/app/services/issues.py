"""Escalation status and issue history: record them here and write the same rows into n8n's tables.

For the status of an escalation n8n's table stays the system of record until the workflows that create escalations
move (waves 3 and 4), so the row is updated there; the change is also written to the audit log. History lines are
stored here (issue_events) and mirrored into n8n's issue_log table, where the dashboard still reads them.
Nothing in this module sends a message or places a call.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.client_tables import ClientTables
from app.domain.approvals import iso_z
from app.domain.issues import history_row, status_update_data
from app.models import Escalation, IssueEvent
from app.services.approvals import MirrorError


def update_status(
    session: Session,
    n8n: ClientTables,
    *,
    entry_id: str,
    status: str,
    note: str,
    actor: str,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    mine = session.scalar(select(Escalation).where(Escalation.ref == entry_id))
    if mine is not None:  # an escalation that lives in this backend: no n8n involved
        return _update_own(session, mine, status=status, note=note, actor=actor, dry_run=dry_run, now=now)
    rows = n8n.get_rows("escalations", "entry_id", entry_id)
    legacy = {
        "RESOLVED": "DONE",
        "WAITING_FOR_CUSTOMER": "IN_PROGRESS",
    }  # n8n's table knows only its three statuses
    data = status_update_data(legacy.get(status.upper(), status), actor, note, now)
    detail = {
        "entry_id": entry_id,
        "from": (rows[0].get("status") if rows else None),
        "to": data["status"],
        "note": data["ar_note"],
        "updated": len(rows),
        "dry_run": dry_run,
    }
    if dry_run:
        audit.record(
            session,
            actor=actor,
            action="escalation.status_dry_run",
            subject_type="escalation",
            subject_id=entry_id,
            detail=detail,
        )
        session.commit()
        return {"ok": True, "updated": len(rows), "dry_run": True}
    if rows:
        n8n.update("escalations", "entry_id", entry_id, data)
    audit.record(
        session,
        actor=actor,
        action="escalation.status",
        subject_type="escalation",
        subject_id=entry_id,
        detail=detail,
    )
    session.commit()
    return {"ok": True, "updated": len(rows), "dry_run": False}


def record_event(
    session: Session,
    n8n: ClientTables,
    *,
    issue_id: str,
    issue_kind: str,
    ref: str,
    event: str,
    summary: str,
    detail: Any,
    event_actor: str,
    acting_user: str,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    at = iso_z(now)
    row = history_row(
        issue_id=issue_id, issue_kind=issue_kind, ref=ref, event=event, summary=summary, detail=detail,
        actor=event_actor or acting_user, at=at,
    )  # fmt: skip
    if dry_run:
        audit.record(
            session,
            actor=acting_user,
            action="issue.event_dry_run",
            subject_type="issue",
            subject_id=row["issue_id"],
            detail={"event": row["event"], "dry_run": True},
        )
        session.commit()
        return {"ok": True, "dry_run": True}
    session.add(
        IssueEvent(
            issue_id=row["issue_id"], issue_kind=row["issue_kind"], ref=row["ref"], event=row["event"],
            summary=row["summary"], detail=row["detail"], actor=row["actor"], at=now,
        )
    )  # fmt: skip
    session.commit()
    try:
        n8n.insert("issue_log", [row])
    except Exception as exc:
        audit.record(
            session,
            actor=acting_user,
            action="issue.event_mirror_failed",
            subject_type="issue",
            subject_id=row["issue_id"],
            detail={"error": str(exc)[:300]},
        )
        session.commit()
        raise MirrorError(
            f"saved here, but writing to n8n's tables failed: {exc}", {"batch_id": None}
        ) from exc
    return {"ok": True, "dry_run": False}


OWN_STATUS = {
    "OPEN": "open",
    "IN_PROGRESS": "in_progress",
    "WAITING_FOR_CUSTOMER": "waiting_customer",
    "RESOLVED": "resolved",
    "DONE": "resolved",  # the dashboard's older name for resolved
}


def _update_own(
    session: Session, row: Escalation, *, status: str, note: str, actor: str, dry_run: bool, now: datetime
) -> dict[str, Any]:
    new = OWN_STATUS[status.upper()]
    detail = {
        "entry_id": row.ref,
        "from": row.status,
        "to": new,
        "note": note[:500],
        "updated": 1,
        "dry_run": dry_run,
    }
    if not dry_run:
        row.status = new
        if new != "resolved" or not row.assigned_to:
            row.assigned_to = actor[
                :120
            ]  # whoever works the case owns it; resolving does not change the owner
        row.resolved_by = actor[:120] if new == "resolved" else ""
        if note or new == "resolved":
            row.ar_note = note[:500]
        row.resolved_at = now if new == "resolved" else None
    audit.record(
        session,
        actor=actor,
        action="escalation.status_dry_run" if dry_run else "escalation.status",
        subject_type="escalation",
        subject_id=row.ref,
        detail=detail,
    )
    session.commit()
    return {"ok": True, "updated": 1, "dry_run": dry_run}
