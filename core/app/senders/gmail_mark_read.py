"""Mark one handled email as read (removes the UNREAD label, nothing else). Needs a token with the gmail.modify
permission (GMAIL_SEND_REFRESH_TOKEN, or GMAIL_REFRESH_TOKEN when that one already has it). Locked like every sender."""

from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed
from app.senders.gmail_send import _token


def mark_as_read(settings: Settings, message_id: str, *, http: Any = None) -> None:
    ensure_allowed("email", settings)
    if not (
        settings.gmail_client_id
        and settings.gmail_client_secret
        and (settings.gmail_send_refresh_token or settings.gmail_refresh_token)
    ):
        raise RuntimeError("email: the GMAIL_* settings are not all set")
    client = http or httpx.Client(timeout=20)
    r = client.post(
        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}/modify",
        json={"removeLabelIds": ["UNREAD"]},
        headers={"Authorization": f"Bearer {_token(settings, client)}"},
    )
    r.raise_for_status()
