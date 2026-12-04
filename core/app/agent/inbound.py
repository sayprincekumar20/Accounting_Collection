"""One inbound text message (SMS, Viber, WhatsApp) -> the right client -> a stored draft. Never sends anything."""

from typing import Any

from sqlalchemy.orm import Session

from app.agent.service import handle_inbound
from app.intake.channels import client_by_phone


def process_inbound(
    session: Session, *, model: Any, zoho: Any, clients: list[dict[str, Any]], parsed: dict[str, Any]
) -> dict[str, Any]:  # fmt: skip
    """parsed = {channel, phone, text, message_id}. Returns {"result": ignored | duplicate | drafted, ...}."""
    client = client_by_phone(clients, parsed["phone"])
    if client is None:
        return {"result": "ignored", "why": "number does not belong to a known client"}
    draft, duplicate = handle_inbound(
        session, model=model, zoho=zoho, client=client, channel=parsed["channel"], message=parsed["text"],
        external_id=f"{parsed['channel']}-{parsed['message_id']}",
    )  # fmt: skip
    return {"result": "duplicate" if duplicate else "drafted", "client_id": client["client_id"], "draft_id": draft.id,
            "status": draft.status}  # fmt: skip
