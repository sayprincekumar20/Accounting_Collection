"""What WhatsApp needs in Twilio, and whether it is in place. Read-only: nothing is sent or changed.

    python -m app.tools.whatsapp_setup

Prints the template to create (text and PDF link), the two webhook addresses to set on the WhatsApp sender, and checks
the template in WHATSAPP_TEMPLATE_SID: approved, and its PDF link pointing at this backend."""

from typing import Any

import httpx

from app.config import Settings, get_settings
from app.services.whatsapp import TEMPLATE_BODY

CONTENT = "https://content.twilio.com/v1/Content"


def _check(s: Settings, http: Any) -> list[str]:
    auth = (s.twilio_account_sid, s.whatsapp_auth_token)
    try:
        c = http.get(f"{CONTENT}/{s.whatsapp_template_sid}", auth=auth)
        c.raise_for_status()
        a = http.get(f"{CONTENT}/{s.whatsapp_template_sid}/ApprovalRequests", auth=auth)
        a.raise_for_status()
    except Exception as exc:  # a lookup that fails is reported, never guessed
        return [f"ERROR: the template could not be read from Twilio ({type(exc).__name__}: {exc})."]
    content, wa = c.json(), (a.json().get("whatsapp") or {})
    name, status = content.get("friendly_name") or wa.get("name") or "?", str(wa.get("status") or "unknown")
    media = [m for t in (content.get("types") or {}).values() for m in (t.get("media") or [])]
    lines = []
    if status == "approved":
        lines.append(f"OK: template {name} is approved by WhatsApp.")
    else:
        lines.append(
            f"WAIT: template {name} is not approved yet ({status}). Template sends fail until it is."
        )
    want = s.public_base_url.rstrip("/") + "/v1/webhooks/media/wa/"
    if s.whatsapp_template_media == "drive":
        lines.append("TEMPORARY: WHATSAPP_TEMPLATE_MEDIA=drive, so the PDF goes through this link (n8n's PDF Proxy, "
                     f"fed with the statement's Google Drive copy): {', '.join(map(str, media)) or 'none'}. "
                     "Switch to the backend template once it is approved.")  # fmt: skip
    elif not any(str(m).startswith(want) for m in media):
        lines.append(
            f"PROBLEM: its PDF link does not point at this backend ({', '.join(map(str, media)) or 'none'})."
        )
    return lines


def report(s: Settings, http: Any = None) -> str:
    base = s.public_base_url.rstrip("/") or "<PUBLIC_BASE_URL is not set>"
    lines = [
        "1. Twilio > Messaging > Senders > WhatsApp senders > your number > Endpoint configuration:",
        f"   Webhook URL for incoming messages: {base}/v1/webhooks/whatsapp",
        f"   Status callback URL:               {base}/v1/webhooks/whatsapp/status",
        "",
        "2. Twilio > Messaging > Content Template Builder > Create new: type 'Media', category 'Utility', language English.",
        f"   Body:  {TEMPLATE_BODY}",
        f"   Media: {base}/v1/webhooks/media/wa/{{{{6}}}}",
        "   Sample values: {{1}} Juan Dela Cruz, {{2}} 1,000.00, {{3}} 0.00, {{4}} 1,000.00, {{5}} December 14, 2026,",
        "   {{6}} sample.pdf. Submit it for WhatsApp approval, then put its SID (HX...) in WHATSAPP_TEMPLATE_SID.",
        "",
    ]
    if not s.whatsapp_template_sid:
        lines.append(
            "WHATSAPP_TEMPLATE_SID is not set: clients outside the 24-hour window cannot be reached on WhatsApp."
        )
    else:
        lines += _check(s, http or httpx.Client(timeout=15))
    return "\n".join(lines)


def main() -> None:
    print(report(get_settings()))


if __name__ == "__main__":
    main()
