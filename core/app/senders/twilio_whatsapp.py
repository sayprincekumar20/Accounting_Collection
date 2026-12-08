"""WhatsApp through Twilio: a free-form reply to a client who wrote to us (inside their 24 hour window)."""

from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed


def send_whatsapp(
    settings: Settings, *, phone: str, text: str, media_url: str = "", http: Any = None
) -> dict[str, Any]:
    ensure_allowed("whatsapp", settings)
    if not (settings.twilio_account_sid and settings.whatsapp_auth_token and settings.twilio_whatsapp_number):
        raise RuntimeError(
            "whatsapp: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_NUMBER must be set"
        )
    own = settings.twilio_whatsapp_number.replace("whatsapp:", "").lstrip("+")
    client = http or httpx.Client(timeout=20)
    r = client.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
        data={"From": f"whatsapp:+{own}", "To": f"whatsapp:+{phone.lstrip('+')}", "Body": text}
        | ({"MediaUrl": media_url} if media_url else {}),
        auth=(settings.twilio_account_sid, settings.whatsapp_auth_token),
    )
    r.raise_for_status()
    return {"provider_id": str(r.json().get("sid", ""))}
