"""Which client does an email thread belong to, and did our automation start it with a reminder? Only replies on a
reminder thread are answered by the agent; any other thread is left to the AR team (same rule as the n8n flow)."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.test_account import TEST_CLIENT_ID
from app.intake.gmail import agent_text
from app.models import ClientMessage


def make_thread_lookup(session: Session) -> Callable[[str], tuple[str | None, bool]]:
    def lookup(thread_id: str) -> tuple[str | None, bool]:
        rows = list(
            session.scalars(select(ClientMessage).where(ClientMessage.thread_id == thread_id).limit(20))
        )
        return (rows[0].client_id if rows else None), any(r.source == "reminder" for r in rows)

    return lookup


def inbound_args(client: dict[str, Any], msg: dict[str, Any]) -> dict[str, Any]:
    """The email-specific arguments of handle_inbound, shared by the timer and the manual tool."""
    return {
        "message": msg["text"], "subject": msg["subject"], "occurred_at": msg["occurred_at"],
        "external_id": f"gmail-{msg['id']}", "thread_id": msg["thread_id"],
        "agent_message": agent_text(msg["from"], msg.get("from_name", ""), msg["text"], msg.get("quoted", "")),
        # the test account is staging only (it is never added in production), and has no reminder thread
        "silent": not msg.get("reminder_thread") and client["client_id"] != TEST_CLIENT_ID,
        "reply_to": {"email": msg["from"], "thread_id": msg["thread_id"], "subject": msg["subject"],
                     "in_reply_to": msg.get("message_id_header", "")},
    }  # fmt: skip
