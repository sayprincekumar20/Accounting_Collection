"""Read one client's conversation, list conversations one per company, and mark an AI draft used or dismissed."""

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.context import actor_name
from app.db import get_session
from app.domain.timeline import build_timeline, conversations
from app.models import ReplyDraft
from app.security import require_service

router = APIRouter(prefix="/v1", tags=["conversations"], dependencies=[Depends(require_service)])

Channel = Literal["email", "sms", "viber", "whatsapp", "voice"]


@router.get("/clients/{client_id}/timeline")
def client_timeline(
    client_id: str,
    channel: Channel | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return build_timeline(session, client_id, channel=channel, limit=limit)


@router.get("/conversations")
def conversation_list(
    state: Literal["waiting", "escalated", "drafts", "promised", "failed"] | None = None,
    channel: Channel | None = None,
    q: str = Query(default="", max_length=120),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return conversations(session, state=state, channel=channel, q=q.strip())


class DraftReview(BaseModel):
    status: Literal["rejected", "sent"]


@router.post("/agent/drafts/{draft_id}/review")
def review_draft(
    draft_id: int, body: DraftReview, session: Session = Depends(get_session), who: str = Depends(actor_name)
) -> dict[str, Any]:
    draft = session.get(ReplyDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="draft not found")
    now = datetime.now(UTC)
    draft.status = body.status
    draft.reviewed_by = who
    draft.reviewed_at = now
    if body.status == "sent":
        draft.sent_at = now
    session.commit()
    return {"id": draft.id, "status": draft.status, "reviewed_by": who}
