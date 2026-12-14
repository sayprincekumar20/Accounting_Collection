"""The assistant audit log and browser error reports. Data only: nothing here sends a message or places a call."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.approvals import get_client_tables
from app.client_tables import ClientTables
from app.db import get_session
from app.models import DashboardLog
from app.security import acting_user, require_service
from app.services.approvals import MirrorError
from app.services.logs import record_dashboard_log
from app.switch_gate import require_core_or_dry_run

router = APIRouter(prefix="/v1", tags=["logs"], dependencies=[Depends(require_service)])
SWITCH = "wave1.logs"


class DashboardLogIn(BaseModel):
    timestamp: str = Field(default="", max_length=200)
    user_name: str = Field(default="", max_length=400)
    session_id: str = Field(default="", max_length=400)
    page: str = Field(default="", max_length=1000)
    action_id: str = Field(default="", max_length=300)
    kind: str = Field(default="", max_length=200)
    args: Any = ""
    status: str = Field(default="", max_length=200)
    result_summary: str = Field(default="", max_length=5000)
    dry_run: bool = False


@router.post("/dashboard-log")
def add_log(
    body: DashboardLogIn,
    actor: str = Depends(acting_user),
    session: Session = Depends(get_session),
    n8n: ClientTables = Depends(get_client_tables),
) -> dict[str, Any]:
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    fields = body.model_dump(exclude={"dry_run"})
    try:
        return record_dashboard_log(session, n8n, body=fields, acting_user=actor, dry_run=body.dry_run)
    except MirrorError as exc:
        raise HTTPException(status_code=502, detail={"message": str(exc), "saved_in_backend": True}) from exc


@router.get("/dashboard-log")
def list_logs(
    limit: int = Query(50, ge=1, le=500),
    action_id: str | None = None,
    session: Session = Depends(get_session),
) -> dict[str, list[dict[str, str]]]:
    stmt = select(DashboardLog).order_by(DashboardLog.id.desc()).limit(limit)
    if action_id:
        stmt = stmt.where(DashboardLog.action_id == action_id)
    return {
        "items": [
            {
                "at": r.at.isoformat(),
                "user_name": r.user_name,
                "page": r.page,
                "action_id": r.action_id,
                "kind": r.kind,
                "status": r.status,
                "result_summary": r.result_summary,
            }
            for r in session.scalars(stmt)
        ]
    }
