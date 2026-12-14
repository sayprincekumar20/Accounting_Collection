"""Assistant audit log and browser error reports: store here, mirror to n8n's assistant_audit_log table.
Data only: nothing in this module sends a message or places a call."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app import audit
from app.client_tables import ClientTables
from app.domain.logs import log_row, logged_at
from app.models import DashboardLog
from app.services.approvals import MirrorError


def record_dashboard_log(
    session: Session,
    n8n: ClientTables,
    *,
    body: dict[str, Any],
    acting_user: str,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    row = log_row(body, now)
    if dry_run:  # shadow mode: nothing is stored anywhere
        return {"ok": True, "dry_run": True}
    session.add(
        DashboardLog(
            at=logged_at(row, now),
            timestamp_text=row["timestamp"],
            user_name=row["user_name"],
            session_id=row["session_id"],
            page=row["page"],
            action_id=row["action_id"],
            kind=row["kind"],
            args=row["args"],
            status=row["status"],
            result_summary=row["result_summary"],
        )
    )
    session.commit()
    try:
        n8n.insert("assistant_audit_log", [row])
    except Exception as exc:
        audit.record(
            session,
            actor=acting_user,
            action="dashboard_log.mirror_failed",
            detail={"action_id": row["action_id"], "error": str(exc)[:300]},
        )
        session.commit()
        raise MirrorError(
            f"saved here, but writing to n8n's table failed: {exc}", {"batch_id": None}
        ) from exc
    return {"ok": True, "dry_run": False}
