"""Email replies through Gmail, in the same thread as the client's message. The refresh token needs the gmail.send
permission (GMAIL_SEND_REFRESH_TOKEN, or GMAIL_REFRESH_TOKEN when that one already has it)."""

import base64
from email.message import EmailMessage
from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed


def _token(settings: Settings, client: Any) -> str:
    r = client.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": settings.gmail_client_id, "client_secret": settings.gmail_client_secret,
            "refresh_token": settings.gmail_send_refresh_token or settings.gmail_refresh_token,
            "grant_type": "refresh_token",
        },
    )  # fmt: skip
    r.raise_for_status()
    return str(r.json()["access_token"])


def send_email(
    settings: Settings, *, to: str, subject: str, text: str, thread_id: str = "", in_reply_to: str = "",
    attachment: tuple[str, bytes] | None = None, reply: bool = True, http: Any = None
) -> dict[str, Any]:  # fmt: skip
    ensure_allowed("email", settings)
    if not (
        settings.gmail_client_id
        and settings.gmail_client_secret
        and settings.gmail_business_email
        and (settings.gmail_send_refresh_token or settings.gmail_refresh_token)
    ):
        raise RuntimeError("email: the GMAIL_* settings are not all set")  # fmt: skip
    msg = EmailMessage()
    msg["From"], msg["To"] = settings.gmail_business_email, to
    msg["Subject"] = subject if not reply or subject.lower().startswith("re:") else f"Re: {subject}".strip()
    if in_reply_to:
        msg["In-Reply-To"] = msg["References"] = in_reply_to
    msg.set_content(text)
    if attachment:
        kind = "csv" if attachment[0].lower().endswith(".csv") else "pdf"
        msg.add_attachment(
            attachment[1],
            maintype="text" if kind == "csv" else "application",
            subtype=kind,
            filename=attachment[0],
        )
    body: dict[str, Any] = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    if thread_id:
        body["threadId"] = thread_id
    client = http or httpx.Client(timeout=20)
    r = client.post(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", json=body,
        headers={"Authorization": f"Bearer {_token(settings, client)}"},
    )  # fmt: skip
    r.raise_for_status()
    out = r.json()
    return {"provider_id": str(out.get("id", "")), "thread_id": str(out.get("threadId", ""))}
