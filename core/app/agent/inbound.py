"""One inbound text message (SMS, Viber, WhatsApp) -> the right client -> a stored draft. Never sends anything."""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.agent.service import handle_inbound
from app.intake.channels import client_by_phone


def process_inbound(
    session: Session, *, model: Any, zoho: Any, clients: list[dict[str, Any]], parsed: dict[str, Any],
    read_media: Callable[[str], str] | None = None,
    allow: Callable[[dict[str, Any]], bool] | None = None,
    send: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """parsed = {channel, phone, text, message_id}. Returns {"result": ignored | duplicate | drafted, ...}."""
    client = client_by_phone(clients, parsed["phone"])
    if client is None:
        return {"result": "ignored", "why": "number does not belong to a known client"}
    if allow is not None and not allow(parsed):
        return {"result": "ignored", "why": "not a conversation this team handles"}
    text = parsed["text"]
    if parsed.get("attachment_url") and read_media is not None:
        try:
            note = read_media(parsed["attachment_url"])
        except Exception:  # never lose the message because its attachment could not be read
            note = "[The attachment could not be read automatically: open it in Messages]"
        text = note if text.startswith("[The client sent an attachment]") else f"{text}\n{note}"
    draft, duplicate = handle_inbound(
        session, model=model, zoho=zoho, client=client, channel=parsed["channel"], message=text,
        external_id=f"{parsed['channel']}-{parsed['message_id']}", reply_to={"phone": parsed["phone"]}, send=send,
    )  # fmt: skip
    return {"result": "duplicate" if duplicate else "drafted", "client_id": client["client_id"], "draft_id": draft.id,
            "status": draft.status}  # fmt: skip
