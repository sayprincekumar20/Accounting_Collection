"""Read-only: the old table shapes the Messages page and its badges read. Never writes, never sends."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.domain.compat_rows import conversation_row, escalation_row, promise_row
from app.models import ClientMessage, Escalation, Promise
from app.security import require_service

router = APIRouter(prefix="/v1/compat", tags=["compat"], dependencies=[Depends(require_service)])
SWITCH = "wave3.messages"
LIMIT = 20000


@router.get("/tables/{name}")
def table_rows(name: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    if name == "conversations":
        stmt = select(ClientMessage).order_by(ClientMessage.occurred_at.desc(), ClientMessage.id.desc())
        return {"rows": [conversation_row(m) for m in session.scalars(stmt.limit(LIMIT))]}
    if name == "escalations":
        stmt = select(Escalation).order_by(Escalation.created_at.desc(), Escalation.id.desc())
        return {"rows": [escalation_row(e) for e in session.scalars(stmt.limit(LIMIT))]}
    if name == "promise_history":
        stmt = select(Promise).order_by(Promise.created_at.desc(), Promise.id.desc())
        return {"rows": [promise_row(p) for p in session.scalars(stmt.limit(LIMIT))]}
    raise HTTPException(status_code=404, detail=f"No compat table '{name}'")
