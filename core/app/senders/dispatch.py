"""One entry point: send this reply on the channel the client used, to the address it came from."""

from typing import Any

from app.config import Settings, get_settings
from app.outbound import ensure_allowed
from app.senders.gmail_send import send_email
from app.senders.telerivet import send_text
from app.senders.twilio_whatsapp import send_whatsapp

AUTO_CHANNELS = ("sms", "viber", "whatsapp", "email")  # voice is spoken live by the voice provider, not sent


def dispatch(
    channel: str, reply_to: dict[str, Any], text: str, *, settings: Settings | None = None, http: Any = None
) -> dict[str, Any]:  # fmt: skip
    settings = settings or get_settings()
    ensure_allowed(channel, settings)
    if channel in ("sms", "viber"):
        return send_text(settings, channel=channel, phone=str(reply_to["phone"]), text=text, http=http)
    if channel == "whatsapp":
        return send_whatsapp(settings, phone=str(reply_to["phone"]), text=text, http=http)
    if channel == "email":
        return send_email(settings, to=str(reply_to["email"]), subject=str(reply_to.get("subject", "")), text=text,
                          thread_id=str(reply_to.get("thread_id", "")), in_reply_to=str(reply_to.get("in_reply_to", "")),
                          http=http)  # fmt: skip
    raise ValueError(f"replies on {channel} are not sent by the backend")
