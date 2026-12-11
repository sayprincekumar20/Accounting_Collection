from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.approvals import _history, _history_row
from app.api.contacts import build_clients
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.approval_scope import approved_scope, multibranch_client_ids
from app.domain.approvals import company_key
from app.domain.client_context import build_context, build_note
from app.domain.cycle import cycle_start
from app.models import Approval, ClientMessage, ClientNote, Escalation, Promise
from app.security import require_service
from app.services import context as svc

router = APIRouter(prefix="/v1", tags=["context"], dependencies=[Depends(require_service)])
MANILA = ZoneInfo("Asia/Manila")


def actor_name(x_acting_user: str | None = Header(default=None)) -> str:
    return unquote(x_acting_user or "").strip()[:80] or "agent"


def known_client(session: Session, settings: Settings, client_id: str) -> dict[str, Any]:
    day = datetime.now(MANILA).date().isoformat()
    clients = build_clients(session, settings, day)
    found = next((c for c in clients if c["client_id"] == client_id), None)
    if found is None:
        raise HTTPException(status_code=404, detail="client not found among the collectible clients")
    found["_multibranch"] = client_id in multibranch_client_ids(clients)
    return found


class MessageIn(BaseModel):
    channel: str = Field(min_length=1, max_length=30)
    direction: Literal["in", "out"]
    subject: str = Field(default="", max_length=500)
    body: str = ""
    external_id: str | None = Field(default=None, max_length=200)
    occurred_at: datetime | None = None
    invoice_numbers: list[str] = Field(default_factory=list, max_length=200)
    source: str = Field(default="live", max_length=40)
    author: Literal["client", "reminder", "ai", "ar", "grace", "system"] | None = None
    sent_by: str = Field(default="", max_length=80)


@router.post("/clients/{client_id}/messages", status_code=201)
def post_message(
    client_id: str,
    item: MessageIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: str = Depends(actor_name),
) -> dict[str, Any]:
    known_client(session, settings, client_id)
    new_id, duplicate = svc.add_message(session, actor=actor, client_id=client_id, data=item.model_dump())
    return {"id": new_id, "duplicate": duplicate}


class PromiseIn(BaseModel):
    client_id: str = Field(min_length=1, max_length=250)
    promise_date: date
    reason: str = Field(min_length=1, max_length=60)
    channel: str = Field(default="", max_length=30)


@router.post("/promises", status_code=201)
def post_promise(
    item: PromiseIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: str = Depends(actor_name),
) -> dict[str, Any]:
    known_client(session, settings, item.client_id)
    if item.promise_date < datetime.now(MANILA).date():
        raise HTTPException(status_code=422, detail="promise_date must be today or later (Manila)")
    new_id = svc.add_promise(
        session,
        actor=actor,
        client_id=item.client_id,
        promise_date=item.promise_date,
        reason=item.reason,
        channel=item.channel,
    )
    return {"id": new_id}


class EscalationIn(BaseModel):
    client_id: str = Field(min_length=1, max_length=250)
    channel: str = Field(default="", max_length=30)
    reason: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=8000)


@router.post("/escalations", status_code=201)
def post_escalation(
    item: EscalationIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: str = Depends(actor_name),
) -> dict[str, Any]:
    client = known_client(session, settings, item.client_id)
    ref = svc.add_escalation(
        session,
        actor=actor,
        client_id=item.client_id,
        client_name=client.get("client_name", ""),
        channel=item.channel,
        reason=item.reason,
        summary=item.summary,
    )
    return {"ref": ref}


class EscalationPatch(BaseModel):
    status: Literal["open", "in_progress", "waiting_customer", "resolved"] | None = None
    assigned_to: str | None = Field(default=None, max_length=120)


@router.patch("/escalations/{ref}")
def patch_escalation(
    ref: str, item: EscalationPatch, session: Session = Depends(get_session), actor: str = Depends(actor_name)
) -> dict[str, Any]:
    if not svc.update_escalation(
        session, actor=actor, ref=ref, status=item.status, assigned_to=item.assigned_to
    ):
        raise HTTPException(status_code=404, detail="escalation not found")
    return {"ref": ref, "ok": True}


def _esc(e: Escalation) -> dict[str, Any]:
    return {
        "ref": e.ref, "client_id": e.client_id, "client_name": e.client_name, "channel": e.channel,
        "reason": e.reason, "summary": e.summary, "status": e.status, "assigned_to": e.assigned_to,
        "created_at": e.created_at, "resolved_at": e.resolved_at,
    }  # fmt: skip


@router.get("/escalations")
def list_escalations(
    status: Literal["open", "in_progress", "waiting_customer", "resolved"] | None = None,
    limit: int = 200,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    q = (
        select(Escalation)
        .order_by(Escalation.created_at.desc(), Escalation.id.desc())
        .limit(max(1, min(limit, 500)))
    )
    if status:
        q = q.where(Escalation.status == status)
    rows = [_esc(e) for e in session.scalars(q)]
    return {"escalations": rows, "count": len(rows)}


@router.get("/clients/{client_id}/context")
def client_context(
    client_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Everything an agent needs to answer this client: the approved scope, the open promise, the last messages,
    past weeks, open cases and a short note. Read-only; amounts carry their as-of date."""
    return pack_for(session, known_client(session, settings, client_id), client_id)


def pack_for(session: Session, client: dict[str, Any], client_id: str) -> dict[str, Any]:
    """The context pack of one client (also used by the reply agent, which already holds the client)."""
    key = company_key(client_id)
    row = session.get(Approval, key)
    approval = (
        {
            "approved": row.approved, "approved_at": row.approved_at, "approved_by": row.approved_by,
            "excluded_invoices": row.excluded_invoices or [], "invoice_plan": row.invoice_plan or {},
            "allow_multibranch": row.allow_multibranch,
        }
        if row
        else None
    )  # fmt: skip
    history = [_history_row(h) for h in _history(session, key, 8)]
    scope = approved_scope(
        client,
        approval,
        cycle_start=cycle_start(),
        multibranch=bool(client.get("_multibranch")),
        history=history,
    )
    messages = [
        {
            "id": m.id, "channel": m.channel, "direction": m.direction, "subject": m.subject, "body": m.body,
            "occurred_at": m.occurred_at, "invoice_numbers": m.invoice_numbers,
        }
        for m in session.scalars(
            select(ClientMessage)
            .where(ClientMessage.client_id == client_id)
            .order_by(ClientMessage.occurred_at.desc(), ClientMessage.id.desc())
            .limit(50)
        )
    ]  # fmt: skip
    promises = [
        {"promise_date": p.promise_date, "reason": p.reason, "channel": p.channel, "status": p.status}
        for p in session.scalars(
            select(Promise).where(Promise.client_id == client_id).order_by(Promise.id.desc())
        )
    ]
    escalations = [
        _esc(e) for e in session.scalars(select(Escalation).where(Escalation.client_id == client_id))
    ]
    today = datetime.now(MANILA).date()
    note = _refresh_note(session, client_id, messages, promises, escalations, today)
    return build_context(
        scope=scope,
        messages=messages,
        promises=promises,
        escalations=escalations,
        history=history,
        note=note,
        today=today,
    )


def _refresh_note(session, client_id, messages, promises, escalations, today) -> str:  # type: ignore[no-untyped-def]
    newest = messages[0]["id"] if messages else 0
    row = session.get(ClientNote, client_id)
    if row and row.generated_from_message_id == newest:
        return row.note
    note = build_note(messages, promises, escalations, today=today)
    if not note and row is None:
        return ""
    if row is None:
        session.add(ClientNote(client_id=client_id, note=note, generated_from_message_id=newest))
    else:
        row.note, row.generated_from_message_id = note, newest
    session.commit()
    return note
