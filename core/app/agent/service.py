"""Handles one inbound client message: store it, run the reply agent, store the draft. Never sends anything."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.agent.graph import run_agent
from app.domain.approvals import company_key
from app.models import ReplyDraft
from app.services import context as svc


def handle_inbound(
    session: Session, *, model: Any, zoho: Any, client: dict[str, Any], channel: str, message: str,
    external_id: str | None = None, subject: str = "", occurred_at: datetime | None = None, actor: str = "agent",
) -> tuple[ReplyDraft, bool]:  # fmt: skip
    """Returns (draft, duplicate). The same channel + external_id is answered once."""
    cid = client["client_id"]
    message_id, duplicate = svc.add_message(
        session, actor=actor, client_id=cid,
        data={"channel": channel, "direction": "in", "subject": subject, "body": message, "external_id": external_id,
              "occurred_at": occurred_at, "source": "live"},
    )  # fmt: skip
    if duplicate:
        existing = session.scalar(select(ReplyDraft).where(ReplyDraft.inbound_message_id == message_id))
        if existing:
            return existing, True
    result = run_agent(
        session, model=model, client=client, channel=channel, message=message, zoho=zoho, actor="agent"
    )
    draft = ReplyDraft(
        client_id=cid, company_key=company_key(cid), channel=channel, inbound_message_id=message_id,
        reply_text=result["reply_text"], status="suppressed" if result["suppressed"] else "draft",
        summary=result["summary"], notified_ar=result["notified_ar"], promise_recorded=result["promise_recorded"],
        guard_notes=result["guard_notes"], tool_log=result["tool_log"], model=str(getattr(model, "model_name", "")),
    )  # fmt: skip
    session.add(draft)
    audit.record(session, actor="agent", action="agent.draft", subject_type="client", subject_id=cid,
                 detail={"status": draft.status, "notified_ar": draft.notified_ar})  # fmt: skip
    session.commit()
    return draft, False
