"""Read one client's conversation, list conversations one per company, and mark an AI draft used or dismissed."""

from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.api.context import actor_name
from app.db import get_session
from app.domain.timeline import build_timeline, conversations
from app.engine.callbacks import mark_done, open_callbacks
from app.models import ReminderEvent, ReminderQueue, ReplyDraft
from app.security import require_service
from app.services import context as svc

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
    state: Literal["waiting", "escalated", "drafts", "promised", "failed", "followup"] | None = None,
    channel: Channel | None = None,
    q: str = Query(default="", max_length=120),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return conversations(session, state=state, channel=channel, q=q.strip())


class FollowupDone(BaseModel):
    note: str = Field(default="", max_length=500)


@router.post("/followups/{queue_id}/done")
def followup_done(
    queue_id: int, body: FollowupDone, session: Session = Depends(get_session), who: str = Depends(actor_name)
) -> dict[str, Any]:
    """AR closes a call follow-up handled another way (paid, answered by email). Records who and why; the engine's
    own call record is left as it is. Sends nothing."""
    q = session.get(ReminderQueue, queue_id)
    if q is None or q.kind != "CALL" or q.manual:
        raise HTTPException(status_code=404, detail="follow-up not found")
    session.add(
        ReminderEvent(queue_id=q.id, event="FOLLOWUP_DONE", actor=who, detail={"note": body.note.strip()})
    )
    session.commit()
    return {"queue_id": q.id, "done_by": who}


@router.get("/callbacks")
def callback_list(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Clients who called Grace's AR number back and are waiting for AR to call them (To do -> Calls)."""
    return {"items": open_callbacks(session)}


@router.post("/callbacks/{phone}/done")
def callback_done(
    phone: str, session: Session = Depends(get_session), who: str = Depends(actor_name)
) -> dict[str, Any]:
    """AR called the client back or dealt with it another way. Sends nothing; a new call opens it again."""
    if not mark_done(session, phone, who=who):
        raise HTTPException(status_code=404, detail="callback not found")
    return {"phone": phone, "done_by": who}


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


class ManualCall(BaseModel):
    outcome: Literal["talked", "no_answer", "promised"]
    note: str = Field(default="", max_length=1000)
    promise_date: date | None = None

    @model_validator(mode="after")
    def _promise_needs_a_date(self) -> "ManualCall":
        if self.outcome == "promised" and self.promise_date is None:
            raise ValueError("promise_date is required when the client promised to pay")
        return self


OUTCOME_TEXT = {"talked": "Talked to the client", "no_answer": "No answer", "promised": "Promised to pay"}


@router.post("/clients/{client_id}/manual-call", status_code=201)
def manual_call(
    client_id: str, body: ManualCall, session: Session = Depends(get_session), who: str = Depends(actor_name)
) -> dict[str, Any]:
    """AR called the client by hand: kept in the client's conversation and call history (and the promise, if one was
    given). The client stays in the normal workflow; nothing is escalated or sent."""
    first = OUTCOME_TEXT[body.outcome] + (f" by {body.promise_date.isoformat()}" if body.promise_date else "")
    text = f"{first}." + (f"\n{body.note.strip()}" if body.note.strip() else "")
    message_id, _ = svc.add_message(
        session,
        actor=who,
        client_id=client_id,
        data={
            "channel": "voice",
            "direction": "out",
            "subject": "Manual call",
            "body": text,
            "source": "ar",
            "author": "ar",
            "sent_by": who,
        },  # fmt: skip
    )
    promise_id = None
    if body.outcome == "promised" and body.promise_date is not None:
        promise_id = svc.add_promise(
            session, actor=who, client_id=client_id, promise_date=body.promise_date, reason="payment_promise",
            channel="voice",
        )  # fmt: skip
    return {"message_id": message_id, "promise_id": promise_id}
