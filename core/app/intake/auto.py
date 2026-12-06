"""Automatic Gmail intake: every few minutes the backend reads the collections mailbox (read-only) and makes reply DRAFTS
for client emails it has not answered yet (the same message is never answered twice). Nothing is sent or marked.

Off unless AUTO_INTAKE_MINUTES is above 0. Needs the GMAIL_* settings, OPENAI_API_KEY and the Zoho keys."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agent.service import handle_inbound
from app.config import Settings, get_settings
from app.db import get_engine
from app.domain.approval_scope import multibranch_client_ids
from app.intake.gmail import GmailClient, run_intake
from app.senders.dispatch import dispatch

log = logging.getLogger("rgf.intake")
WINDOW_HOURS = 12
LIMIT = 40


def missing_settings(s: Settings) -> list[str]:
    gaps = [n for n, v in (("GMAIL_CLIENT_ID", s.gmail_client_id), ("GMAIL_CLIENT_SECRET", s.gmail_client_secret),
                           ("GMAIL_REFRESH_TOKEN", s.gmail_refresh_token), ("GMAIL_BUSINESS_EMAIL", s.gmail_business_email),
                           ("OPENAI_API_KEY", s.openai_api_key)) if not v]  # fmt: skip
    return gaps


def run_once(
    s: Settings | None = None, *, gmail: Any = None, model: Any = None, zoho: Any = None,
    clients: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """One pass. Dependencies are injectable for tests; in production they are built from the settings."""
    s = s or get_settings()
    gaps = missing_settings(s)
    if gaps and gmail is None:
        return {"skipped": f"not set: {', '.join(gaps)}"}
    with Session(get_engine()) as session:
        if clients is None:
            from app.api.contacts import build_clients

            clients = build_clients(session, s, datetime.now(UTC).date().isoformat())
        multi = multibranch_client_ids(clients)
        for c in clients:
            c["_multibranch"] = c["client_id"] in multi
        if gmail is None:
            from langchain_openai import ChatOpenAI

            from app.zoho_client import ZohoClient

            gmail, zoho = GmailClient(s), ZohoClient(s)
            model = ChatOpenAI(model=s.openai_model, api_key=s.openai_api_key, timeout=60)

        def send(channel, reply_to, text):  # type: ignore[no-untyped-def]
            return dispatch(channel, reply_to, text, settings=s)

        def handle(client, msg):  # type: ignore[no-untyped-def]
            return handle_inbound(session, model=model, zoho=zoho, client=client, channel="email", message=msg["text"],
                                  external_id=f"gmail-{msg['id']}", subject=msg["subject"],
                                  occurred_at=msg["occurred_at"], actor="automatic intake",
                                  reply_to={"email": msg["from"], "thread_id": msg["thread_id"], "subject": msg["subject"],
                                            "in_reply_to": msg["message_id_header"]},
                                  send=send)  # fmt: skip

        return run_intake(gmail, clients=clients, handle=handle, own_address=s.gmail_business_email,
                          since_hours=WINDOW_HOURS, limit=LIMIT)  # fmt: skip


async def loop(minutes: float) -> None:
    await asyncio.sleep(180)  # let the server finish starting
    while True:
        try:
            out = await asyncio.to_thread(run_once)
            if out.get("answered") or out.get("duplicates") is None:
                log.info("intake: %s", out)
        except Exception:  # never let the loop die; the next pass tries again
            log.exception("intake pass failed")
        await asyncio.sleep(minutes * 60)
