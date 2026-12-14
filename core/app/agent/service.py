"""Handles one inbound client message: store it, run the reply agent, and send its answer on the same channel. Nothing is
sent unless the guards passed AND the outbound lock is open; otherwise the answer is kept (status draft, with a note)
so the team can see what the agent would have said. A person steps in through escalations and the Messages pages."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.agent.graph import run_agent
from app.domain.approvals import company_key
from app.models import ReplyDraft
from app.outbound import OutboundDisabled
from app.services import context as svc


def handle_inbound(
    session: Session, *, model: Any, zoho: Any, client: dict[str, Any], channel: str, message: str,
    external_id: str | None = None, subject: str = "", occurred_at: datetime | None = None, actor: str = "agent",
    reply_to: dict[str, Any] | None = None, send: Callable[..., dict[str, Any]] | None = None,
    agent_message: str | None = None, silent: bool = False, thread_id: str = "",
) -> tuple[ReplyDraft, bool]:  # fmt: skip
    """Returns (draft, duplicate). The same channel + external_id is answered once."""
    cid = client["client_id"]
    message_id, duplicate = svc.add_message(
        session, actor=actor, client_id=cid,
        data={"channel": channel, "direction": "in", "subject": subject, "body": message, "external_id": external_id,
              "occurred_at": occurred_at, "source": "live", "thread_id": thread_id, "author": "client"},
    )  # fmt: skip
    if duplicate:
        existing = session.scalar(select(ReplyDraft).where(ReplyDraft.inbound_message_id == message_id))
        if existing:
            return existing, True
    session.commit()  # the client's message is kept even if the AI step below fails
    try:
        result = run_agent(
            session,
            model=model,
            client=client,
            channel=channel,
            message=agent_message or message,
            zoho=zoho,
            actor="agent",
            force_silent=silent,
        )
    except Exception as exc:
        session.rollback()
        _ai_failed(session, client, channel, message, message_id, exc)
        raise
    draft = ReplyDraft(
        client_id=cid,
        company_key=company_key(cid),
        channel=channel,
        inbound_message_id=message_id,
        reply_text=result["reply_text"],
        status="suppressed" if result["suppressed"] else "draft",
        summary=result["summary"],
        notified_ar=result["notified_ar"],
        promise_recorded=result["promise_recorded"],
        guard_notes=result["guard_notes"],
        tool_log=result["tool_log"],
        model=str(getattr(model, "model_name", "")),
        reply_to=reply_to or {},
    )
    if silent and "Not a reminder thread: the AR team replies" not in draft.guard_notes:
        draft.guard_notes = [*draft.guard_notes, "Not a reminder thread: the AR team replies"]  # fmt: skip
    session.add(draft)
    audit.record(session, actor="agent", action="agent.draft", subject_type="client", subject_id=cid,
                 detail={"status": draft.status, "notified_ar": draft.notified_ar})  # fmt: skip
    session.commit()
    if send is not None and draft.status == "draft":
        send_draft(session, draft, send=send, who="agent (automatic)")
    return draft, False


def _ai_failed(
    session: Session, client: dict[str, Any], channel: str, message: str, message_id: int, exc: Exception
) -> None:
    """The AI could not read a client's reply: the reply is saved; this tells the AR team to answer it themselves."""
    from app.engine.alerts import raise_alert

    name = str(client.get("client_name") or client["client_id"])
    raise_alert(
        session, key=f"ai_failed:{message_id}", severity="urgent", category="ai",
        title=f"{name}: the AI could not read a {channel} reply",
        detail=f'The client wrote: "{message[:300]}". It is saved in Messages; nothing was answered. '
        f"Reason: {type(exc).__name__}: {str(exc)[:200]}",
        affected=name, fix="Open the client in Messages and answer yourself; check the OpenAI key and credit.",
    )  # fmt: skip
    session.commit()


def send_draft(session: Session, draft: ReplyDraft, *, send: Callable[..., dict[str, Any]], who: str) -> bool:
    """Sends the draft to the address it came from. Returns True when it went out. A locked outbound, a missing address or a
    provider error leaves the draft as it was (with a note) so a person can see it and decide."""
    note = ""
    try:
        if not draft.reply_to:
            raise RuntimeError("no address to reply to")
        send(draft.channel, draft.reply_to, draft.reply_text)
    except OutboundDisabled:
        note = "Not sent: outbound sending is locked"
    except Exception as exc:  # noqa: BLE001 - the provider's error text is shown to the AR team, never raised to a client
        note = f"Not sent: {str(exc)[:200]}"
        draft.send_error = note
    if note:
        if note not in draft.guard_notes:
            draft.guard_notes = [*draft.guard_notes, note]
        session.commit()
        return False
    now = datetime.now(UTC)
    draft.status, draft.sent_at, draft.send_error = "sent", now, ""
    if not draft.reviewed_by:
        draft.reviewed_by, draft.reviewed_at = who, now
    svc.add_message(
        session, actor=who, client_id=draft.client_id,
        data={"channel": draft.channel, "direction": "out", "subject": str(draft.reply_to.get("subject", "")),
              "body": draft.reply_text, "external_id": f"reply-{draft.id}", "occurred_at": now, "source": "agent",
              "author": "ai"},
    )  # fmt: skip
    audit.record(session, actor=who, action="agent.sent", subject_type="reply_draft", subject_id=str(draft.id),
                 detail={"channel": draft.channel})  # fmt: skip
    session.commit()
    return True
