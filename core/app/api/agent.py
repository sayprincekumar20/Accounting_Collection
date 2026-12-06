from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.agent.service import handle_inbound, send_draft
from app.api.context import actor_name, known_client
from app.config import Settings, get_settings
from app.db import get_session
from app.models import ClientMessage, ReplyDraft
from app.security import acting_user, require_service
from app.senders.dispatch import dispatch
from app.services import channel_modes
from app.zoho_client import ZohoClient, direct_enabled

router = APIRouter(prefix="/v1/agent", tags=["agent"], dependencies=[Depends(require_service)])


def get_agent_model(settings: Settings = Depends(get_settings)) -> Any:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured")
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=settings.openai_model, api_key=settings.openai_api_key, timeout=60, max_retries=2)


def get_agent_zoho(settings: Settings = Depends(get_settings)) -> Any:
    if not direct_enabled(settings):
        raise HTTPException(status_code=503, detail="Zoho keys are not configured")
    return ZohoClient(settings)


class ReplyRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=250)
    channel: str = Field(min_length=1, max_length=30)
    message: str = Field(min_length=1, max_length=20000)
    external_id: str | None = Field(default=None, max_length=200)
    subject: str = Field(default="", max_length=500)
    occurred_at: datetime | None = None


def _draft_out(d: ReplyDraft, inbound_text: str = "") -> dict[str, Any]:
    return {
        "id": d.id, "client_id": d.client_id, "channel": d.channel, "inbound_message_id": d.inbound_message_id,
        "reply_text": d.reply_text, "status": d.status, "summary": d.summary, "notified_ar": d.notified_ar,
        "promise_recorded": d.promise_recorded, "guard_notes": d.guard_notes, "tool_log": d.tool_log,
        "model": d.model, "inbound_text": inbound_text, "sent_at": d.sent_at, "send_error": d.send_error, "created_at": d.created_at, "reviewed_by": d.reviewed_by, "reviewed_at": d.reviewed_at,
    }  # fmt: skip


@router.post("/replies", status_code=201)
def create_reply(
    item: ReplyRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    model: Any = Depends(get_agent_model),
    zoho: Any = Depends(get_agent_zoho),
    actor: str = Depends(actor_name),
) -> dict[str, Any]:
    """Runs the reply agent on one client message and stores the answer as a DRAFT. Nothing is sent."""
    client = known_client(session, settings, item.client_id)
    draft, duplicate = handle_inbound(
        session, model=model, zoho=zoho, client=client, channel=item.channel, message=item.message,
        external_id=item.external_id, subject=item.subject, occurred_at=item.occurred_at, actor=actor,
    )  # fmt: skip
    return {"duplicate": duplicate, "draft": _draft_out(draft, _inbound_text(session, draft))}


def _inbound_text(session: Session, d: ReplyDraft) -> str:
    row = session.get(ClientMessage, d.inbound_message_id) if d.inbound_message_id else None
    return row.body if row else ""


@router.get("/drafts")
def list_drafts(
    status: Literal["draft", "approved", "rejected", "sent", "suppressed"] | None = None,
    limit: int = 100,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    q = select(ReplyDraft).order_by(ReplyDraft.id.desc()).limit(max(1, min(limit, 500)))
    if status:
        q = q.where(ReplyDraft.status == status)
    rows = [_draft_out(d, _inbound_text(session, d)) for d in session.scalars(q)]
    return {"drafts": rows, "count": len(rows)}


class ReviewRequest(BaseModel):
    status: Literal["approved", "rejected"]


@router.patch("/drafts/{draft_id}")
def review_draft(
    draft_id: int,
    item: ReviewRequest,
    session: Session = Depends(get_session),
    who: str = Depends(acting_user),
) -> dict[str, Any]:
    """Accounting's decision on a draft. Approving does NOT send it: sending stays locked until the owner allows it."""
    d = session.get(ReplyDraft, draft_id)
    if d is None:
        raise HTTPException(status_code=404, detail="draft not found")
    if d.status != "draft":
        raise HTTPException(status_code=409, detail=f"draft is already {d.status}")
    d.status, d.reviewed_by, d.reviewed_at = item.status, who, datetime.now(UTC)
    audit.record(session, actor=who, action="agent.review", subject_type="reply_draft", subject_id=str(d.id),
                 detail={"status": item.status})  # fmt: skip
    session.commit()
    return _draft_out(d, _inbound_text(session, d))


@router.post("/drafts/{draft_id}/send")
def send_approved_draft(
    draft_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    who: str = Depends(acting_user),
) -> dict[str, Any]:
    """Sends a draft a person approved. Does nothing (and says why) while the outbound lock is on."""
    d = session.get(ReplyDraft, draft_id)
    if d is None:
        raise HTTPException(status_code=404, detail="draft not found")
    if d.status != "approved":
        raise HTTPException(
            status_code=409, detail=f"only an approved draft can be sent (this one is {d.status})"
        )
    sent = send_draft(
        session, d, send=lambda ch, to, text: dispatch(ch, to, text, settings=settings), who=who
    )
    return {"sent": sent, "draft": _draft_out(d, _inbound_text(session, d))}


class ModeRequest(BaseModel):
    mode: Literal["review", "auto"]


@router.get("/modes")
def list_modes(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    return {"modes": channel_modes.all_modes(session), "outbound_enabled": settings.outbound_enabled}


@router.put("/modes/{channel}")
def set_mode(
    channel: str, item: ModeRequest, session: Session = Depends(get_session), who: str = Depends(acting_user)
) -> dict[str, Any]:
    """review: a person approves each reply. auto: the agent sends its own reply when the guards pass. Either way nothing
    is sent while the outbound lock is on."""
    try:
        channel_modes.set_mode(session, channel=channel, mode=item.mode, who=who)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"modes": channel_modes.all_modes(session)}


__all__ = ["router", "ClientMessage"]
