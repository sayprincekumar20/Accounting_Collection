"""AI assistant conversations and memory (Prince, 22 Dec 2026).

The dashboard server says who owns the request, from the signed-in session (never from the browser):
- X-Owner-Type: 'team' today, 'employee' once employees have their own logins.
- X-Owner-Id: the team ('ar', 'admin') or the employee id.
- X-Owner-Team: the team the owner belongs to.
- X-Owner-Role: 'admin' may change business memory; anyone else only reads it.
- X-Acting-User: the person's label, for created_by and the memory events.

Every conversation read or change filters by owner, and a conversation of another owner answers 404 (the same as one
that does not exist), so an id cannot be used to reach someone else's history. Deleting a conversation removes its
messages, context state and summary (foreign keys cascade); the memory events record what happened, never the text.
Business memory (scope 'business') is separate and is never touched by deleting or clearing history.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    AssistantContextState,
    AssistantConversation,
    AssistantMemory,
    AssistantMemoryEvent,
    AssistantMessage,
)
from app.security import require_service

router = APIRouter(prefix="/v1/assistant", tags=["assistant-memory"], dependencies=[Depends(require_service)])

MAX_MESSAGE_CHARS = 60_000


@dataclass(frozen=True)
class Owner:
    owner_type: str
    owner_id: str
    team_id: str
    role: str
    actor: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def owner(
    x_owner_type: str | None = Header(default=None),
    x_owner_id: str | None = Header(default=None),
    x_owner_team: str | None = Header(default=None),
    x_owner_role: str | None = Header(default=None),
    x_acting_user: str | None = Header(default=None),
) -> Owner:
    otype = (x_owner_type or "").strip()
    oid = (x_owner_id or "").strip()
    if otype not in ("team", "employee") or not oid or len(oid) > 80:
        raise HTTPException(
            status_code=400, detail="X-Owner-Type (team or employee) and X-Owner-Id are required"
        )
    return Owner(
        owner_type=otype,
        owner_id=oid,
        team_id=(x_owner_team or "").strip()[:40],
        role=(x_owner_role or "member").strip(),
        actor=unquote(x_acting_user or "").strip()[:80] or oid,
    )


def _event(s: Session, who: Owner, event: str, conversation_id: str | None = None, **detail: Any) -> None:
    s.add(
        AssistantMemoryEvent(
            actor=who.actor,
            owner_type=who.owner_type,
            owner_id=who.owner_id,
            event=event,
            conversation_id=conversation_id,
            memory_id=detail.pop("memory_id", None),
            detail=detail,
        )
    )


def _parse_id(cid: str) -> uuid.UUID:
    try:
        return uuid.UUID(cid)
    except ValueError:
        raise HTTPException(status_code=404, detail="Conversation not found") from None


def _owned(s: Session, who: Owner, cid: str) -> AssistantConversation:
    row = s.get(AssistantConversation, _parse_id(cid))
    if row is None or row.owner_type != who.owner_type or row.owner_id != who.owner_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return row


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _conv_out(c: AssistantConversation) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "title": c.title,
        "status": c.status,
        "message_count": c.message_count,
        "created_by": c.created_by,
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
    }


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- conversations


@router.get("/conversations")
def list_conversations(
    status: Literal["active", "archived"] = "active",
    limit: int = Query(100, ge=1, le=500),
    who: Owner = Depends(owner),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = s.scalars(
        select(AssistantConversation)
        .where(
            AssistantConversation.owner_type == who.owner_type,
            AssistantConversation.owner_id == who.owner_id,
            AssistantConversation.status == status,
        )
        .order_by(AssistantConversation.updated_at.desc())
        .limit(limit)
    ).all()
    return {"items": [_conv_out(c) for c in rows]}


class ConversationIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)


@router.put("/conversations/{cid}")
def upsert_conversation(
    cid: str, body: ConversationIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Create a conversation with this id (the dashboard picks a random UUID), or return it when it is the owner's.
    An id that belongs to another owner answers 404, like any id the owner cannot see."""
    row = s.get(AssistantConversation, _parse_id(cid))
    if row is not None:
        return _conv_out(_owned(s, who, cid))
    row = AssistantConversation(
        id=_parse_id(cid),
        owner_type=who.owner_type,
        owner_id=who.owner_id,
        team_id=who.team_id,
        employee_id=who.owner_id if who.owner_type == "employee" else None,
        visibility="owner",
        created_by=who.actor,
        title=(body.title or "New conversation").strip()[:200] or "New conversation",
    )
    s.add(row)
    _event(s, who, "conversation_created", cid)
    s.commit()
    return _conv_out(row)


@router.get("/conversations/{cid}")
def get_conversation(
    cid: str,
    limit: int = Query(500, ge=1, le=2000),
    who: Owner = Depends(owner),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    msgs = s.scalars(
        select(AssistantMessage)
        .where(AssistantMessage.conversation_id == c.id)
        .order_by(AssistantMessage.seq.desc())
        .limit(limit)
    ).all()
    summary = s.scalar(
        select(AssistantMemory).where(
            AssistantMemory.scope == "summary", AssistantMemory.conversation_id == c.id
        )
    )
    ctx = s.get(AssistantContextState, c.id)
    return {
        **_conv_out(c),
        "messages": [
            {
                "seq": m.seq,
                "role": m.role,
                "content": m.content,
                "meta": m.meta,
                "created_at": _iso(m.created_at),
            }
            for m in reversed(msgs)
        ],
        "summary": (
            {
                "content": summary.content,
                "covers_through_seq": summary.covers_through_seq,
                "version": summary.version,
                "updated_at": _iso(summary.updated_at),
            }
            if summary
            else None
        ),
        "context": (
            {
                "focus_client": ctx.focus_client,
                "working_set": ctx.working_set,
                "filters": ctx.filters,
                "last_tools": ctx.last_tools,
                "updated_at": _iso(ctx.updated_at),
            }
            if ctx
            else None
        ),
    }


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "archived"] | None = None


@router.patch("/conversations/{cid}")
def patch_conversation(
    cid: str, body: ConversationPatch, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    if body.title is not None:
        c.title = body.title.strip()[:200] or c.title
        _event(s, who, "conversation_renamed", cid)
    if body.status is not None and body.status != c.status:
        c.status = body.status
        _event(s, who, "conversation_archived" if body.status == "archived" else "conversation_restored", cid)
    c.updated_at = _now()
    s.commit()
    return _conv_out(c)


@router.delete("/conversations/{cid}")
def delete_conversation(
    cid: str, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    n = c.message_count
    s.delete(c)  # messages, context state and summary go with it (ON DELETE CASCADE)
    _event(s, who, "conversation_deleted", cid, messages=n)
    s.commit()
    return {"deleted": cid}


@router.delete("/conversations")
def clear_all(
    confirm: str | None = None, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Every conversation of this owner, active and archived. Needs ?confirm=true. Business memory, audit logs and
    every business record stay."""
    if confirm != "true":
        raise HTTPException(status_code=400, detail="Add confirm=true to delete every conversation")
    res = s.execute(
        delete(AssistantConversation).where(
            AssistantConversation.owner_type == who.owner_type, AssistantConversation.owner_id == who.owner_id
        )
    )
    n = res.rowcount or 0
    _event(s, who, "history_cleared", None, conversations=n)
    s.commit()
    return {"deleted": n}


# ---------------------------------------------------------------- messages


class MessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(default="", max_length=MAX_MESSAGE_CHARS)
    meta: dict[str, Any] = Field(default_factory=dict)


class MessagesIn(BaseModel):
    messages: list[MessageIn] = Field(min_length=1, max_length=50)


@router.post("/conversations/{cid}/messages")
def add_messages(
    cid: str, body: MessagesIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = s.get(AssistantConversation, _parse_id(cid), with_for_update=True)
    if c is None or c.owner_type != who.owner_type or c.owner_id != who.owner_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    last = (
        s.scalar(select(func.max(AssistantMessage.seq)).where(AssistantMessage.conversation_id == c.id)) or 0
    )
    seqs = []
    for i, m in enumerate(body.messages, start=1):
        s.add(
            AssistantMessage(conversation_id=c.id, seq=last + i, role=m.role, content=m.content, meta=m.meta)
        )
        seqs.append(last + i)
    c.message_count = last + len(body.messages)
    c.updated_at = _now()
    if c.status == "archived":  # a new message brings an archived conversation back
        c.status = "active"
    s.commit()
    return {"seqs": seqs}


class MessagePatch(BaseModel):
    confirm_state: Literal["pending", "done", "cancelled"]


@router.patch("/conversations/{cid}/messages/{seq}")
def patch_message(
    cid: str, seq: int, body: MessagePatch, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    m = s.scalar(
        select(AssistantMessage).where(AssistantMessage.conversation_id == c.id, AssistantMessage.seq == seq)
    )
    if m is None or not isinstance(m.meta.get("confirm"), dict):
        raise HTTPException(status_code=404, detail="No confirmation in this message")
    m.meta = {**m.meta, "confirm": {**m.meta["confirm"], "state": body.confirm_state}}
    s.commit()
    return {"seq": seq, "confirm_state": body.confirm_state}


# ---------------------------------------------------------------- short-term context and summary


class ContextIn(BaseModel):
    focus_client: str | None = Field(default=None, max_length=200)
    working_set: dict[str, Any] | None = None
    filters: dict[str, Any] | None = None
    last_tools: list[Any] | None = Field(default=None, max_length=20)


@router.put("/conversations/{cid}/context")
def put_context(
    cid: str, body: ContextIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    ctx = s.get(AssistantContextState, c.id) or AssistantContextState(conversation_id=c.id)
    for field in ("focus_client", "working_set", "filters", "last_tools"):
        value = getattr(body, field)
        if value is not None:
            setattr(ctx, field, value)
    ctx.updated_at = _now()
    s.merge(ctx)
    s.commit()
    return {"ok": True}


class SummaryIn(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
    covers_through_seq: int = Field(ge=0)


@router.put("/conversations/{cid}/summary")
def put_summary(
    cid: str, body: SummaryIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    c = _owned(s, who, cid)
    row = s.scalar(
        select(AssistantMemory).where(
            AssistantMemory.scope == "summary", AssistantMemory.conversation_id == c.id
        )
    )
    if row is None:
        row = AssistantMemory(scope="summary", conversation_id=c.id, created_by=who.actor, version=0)
        s.add(row)
    row.content = body.content
    row.covers_through_seq = body.covers_through_seq
    row.version = (row.version or 0) + 1
    row.updated_by = who.actor
    row.updated_at = _now()
    _event(s, who, "summary_updated", cid, covers_through_seq=body.covers_through_seq)
    s.commit()
    return {"version": row.version}


class ResetIn(BaseModel):
    conversation_id: str | None = None


@router.post("/memory/reset")
def reset_memory(
    body: ResetIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """Forget the summaries and short-term context (client discussed, working set, filters) of one conversation or of
    all the owner's conversations. Messages stay; business memory is never touched."""
    if body.conversation_id:
        ids = [_owned(s, who, body.conversation_id).id]
    else:
        ids = list(
            s.scalars(
                select(AssistantConversation.id).where(
                    AssistantConversation.owner_type == who.owner_type,
                    AssistantConversation.owner_id == who.owner_id,
                )
            )
        )
    if ids:
        s.execute(
            delete(AssistantMemory).where(
                AssistantMemory.scope == "summary", AssistantMemory.conversation_id.in_(ids)
            )
        )
        s.execute(delete(AssistantContextState).where(AssistantContextState.conversation_id.in_(ids)))
    _event(s, who, "memory_reset", body.conversation_id, conversations=len(ids))
    s.commit()
    return {"reset": len(ids)}


# ---------------------------------------------------------------- search


@router.get("/search")
def search(
    q: str = Query(min_length=2, max_length=120),
    status: Literal["active", "archived", "all"] = "all",
    who: Owner = Depends(owner),
    s: Session = Depends(get_session),
) -> dict[str, Any]:
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    mine = [
        AssistantConversation.owner_type == who.owner_type,
        AssistantConversation.owner_id == who.owner_id,
    ]
    if status != "all":
        mine.append(AssistantConversation.status == status)
    hit_msg = (
        select(AssistantMessage.conversation_id, func.min(AssistantMessage.seq).label("seq"))
        .where(AssistantMessage.content.ilike(like))
        .group_by(AssistantMessage.conversation_id)
        .subquery()
    )
    rows = s.execute(
        select(AssistantConversation, hit_msg.c.seq)
        .outerjoin(hit_msg, hit_msg.c.conversation_id == AssistantConversation.id)
        .where(*mine, or_(AssistantConversation.title.ilike(like), hit_msg.c.seq.is_not(None)))
        .order_by(AssistantConversation.updated_at.desc())
        .limit(50)
    ).all()
    out = []
    for c, seq in rows:
        snippet = c.title
        if seq is not None:
            text = (
                s.scalar(
                    select(AssistantMessage.content).where(
                        AssistantMessage.conversation_id == c.id, AssistantMessage.seq == seq
                    )
                )
                or ""
            )
            i = text.lower().find(q.lower())
            snippet = text[max(0, i - 60) : i + len(q) + 60].strip()
        out.append({**_conv_out(c), "snippet": snippet})
    return {"items": out}


# ---------------------------------------------------------------- business memory


class BusinessIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)


class BusinessPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=4000)


def _business_out(m: AssistantMemory) -> dict[str, Any]:
    return {
        "id": m.id,
        "title": m.title,
        "content": m.content,
        "version": m.version,
        "updated_by": m.updated_by,
        "updated_at": _iso(m.updated_at),
    }


def _admin(who: Owner) -> None:
    if not who.is_admin:
        raise HTTPException(status_code=403, detail="Only the admin login can change business memory")


@router.get("/business-memory")
def list_business(who: Owner = Depends(owner), s: Session = Depends(get_session)) -> dict[str, Any]:
    rows = s.scalars(
        select(AssistantMemory).where(AssistantMemory.scope == "business").order_by(AssistantMemory.title)
    ).all()
    return {"items": [_business_out(m) for m in rows]}


@router.post("/business-memory")
def add_business(
    body: BusinessIn, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    _admin(who)
    m = AssistantMemory(
        scope="business",
        title=body.title.strip(),
        content=body.content.strip(),
        created_by=who.actor,
        updated_by=who.actor,
    )
    s.add(m)
    s.flush()
    _event(s, who, "business_memory_created", None, memory_id=m.id)
    s.commit()
    return _business_out(m)


def _business(s: Session, mid: int) -> AssistantMemory:
    m = s.get(AssistantMemory, mid)
    if m is None or m.scope != "business":
        raise HTTPException(status_code=404, detail="Business memory not found")
    return m


@router.patch("/business-memory/{mid}")
def patch_business(
    mid: int, body: BusinessPatch, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    _admin(who)
    m = _business(s, mid)
    if body.title is not None:
        m.title = body.title.strip()
    if body.content is not None:
        m.content = body.content.strip()
    m.version += 1
    m.updated_by = who.actor
    m.updated_at = _now()
    _event(s, who, "business_memory_updated", None, memory_id=m.id)
    s.commit()
    return _business_out(m)


@router.delete("/business-memory/{mid}")
def delete_business(
    mid: int, who: Owner = Depends(owner), s: Session = Depends(get_session)
) -> dict[str, Any]:
    _admin(who)
    m = _business(s, mid)
    s.delete(m)
    _event(s, who, "business_memory_deleted", None, memory_id=mid)
    s.commit()
    return {"deleted": mid}
