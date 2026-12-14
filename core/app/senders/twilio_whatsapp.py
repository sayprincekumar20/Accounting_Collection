"""WhatsApp through Twilio. Free text only reaches a client who wrote to us in the last 24 hours; anyone else gets the
approved template (WHATSAPP_TEMPLATE_SID). Every message asks Twilio to report delivery to this backend."""

import json
import re
from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed


class TemplateNotSet(RuntimeError):
    """No approved WhatsApp template is configured (WHATSAPP_TEMPLATE_SID)."""


def _base(settings: Settings, phone: str) -> dict[str, str]:
    ensure_allowed("whatsapp", settings)
    if not (settings.twilio_account_sid and settings.whatsapp_auth_token and settings.twilio_whatsapp_number):
        raise RuntimeError(
            "whatsapp: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_NUMBER must be set"
        )
    own = settings.twilio_whatsapp_number.replace("whatsapp:", "").lstrip("+")
    data = {"From": f"whatsapp:+{own}", "To": f"whatsapp:+{phone.replace('whatsapp:', '').lstrip('+')}"}
    if settings.public_base_url:
        data["StatusCallback"] = settings.public_base_url.rstrip("/") + "/v1/webhooks/whatsapp/status"
    return data


def _post(settings: Settings, data: dict[str, str], http: Any) -> dict[str, Any]:
    client = http or httpx.Client(timeout=20)
    r = client.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
        data=data,
        auth=(settings.twilio_account_sid, settings.whatsapp_auth_token),
    )
    r.raise_for_status()
    return {"provider_id": str(r.json().get("sid", ""))}


def send_whatsapp(
    settings: Settings, *, phone: str, text: str, media_url: str = "", http: Any = None
) -> dict[str, Any]:
    """Free text (with an optional file): only inside the client's 24-hour window."""
    data = _base(settings, phone) | {"Body": text} | ({"MediaUrl": media_url} if media_url else {})
    return _post(settings, data, http)


def _clean(v: Any) -> str:
    """WhatsApp refuses template values with newlines, tabs or 4+ spaces in a row."""
    return re.sub(r"\s+", " ", str(v or "")).strip()


def send_whatsapp_template(
    settings: Settings, *, phone: str, variables: dict[str, Any], http: Any = None
) -> dict[str, Any]:
    """The approved template: reaches a client whatever their 24-hour window."""
    data = _base(settings, phone)
    if not settings.whatsapp_template_sid:
        raise TemplateNotSet("No approved WhatsApp template is set (WHATSAPP_TEMPLATE_SID).")
    data |= {
        "ContentSid": settings.whatsapp_template_sid,
        "ContentVariables": json.dumps({k: _clean(v) for k, v in variables.items()}),
    }
    return _post(settings, data, http)
