"""SMS and Viber through the Telerivet gateway. The reply goes out on the same route the client wrote on."""

import base64
from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed

BASE = "https://api.telerivet.com/v1"


def send_text(
    settings: Settings,
    *,
    channel: str,
    phone: str,
    text: str,
    file: tuple[str, bytes] | None = None,
    http: Any = None,
) -> dict[str, Any]:
    ensure_allowed(channel, settings)
    if channel == "viber":
        project, route = settings.telerivet_viber_project_id, settings.sms_viber_route_id
    elif channel == "sms":
        project, route = settings.telerivet_project_id, settings.telerivet_sms_phone_id
    else:
        raise ValueError(f"not a gateway channel: {channel}")
    if not (settings.telerivet_api_key and project and route):
        raise RuntimeError(f"{channel}: TELERIVET_API_KEY, the project id and the route id must all be set")
    client = http or httpx.Client(timeout=20)
    payload: dict[str, Any] = {"to_number": f"+{phone.lstrip('+')}", "content": text, "route_id": route}
    secret = next((x.strip() for x in settings.sms_webhook_secrets.split(",") if x.strip()), "")
    if (
        settings.public_base_url and secret
    ):  # delivery receipts come back to the same public webhook (send_status)
        payload["status_url"] = settings.public_base_url.rstrip("/") + "/v1/webhooks/sms"
        payload["status_secret"] = secret
    if file:  # the PDF travels inside the request (a data URI), so no link is ever sent; Telerivet allows up to 5 MB
        name, data = file
        payload["media"] = [
            {
                "url": "data:application/pdf;base64," + base64.b64encode(data).decode(),
                "type": "application/pdf",
                "filename": name,
            }  # fmt: skip
        ]
    r = client.post(
        f"{BASE}/projects/{project}/messages/send",
        json=payload,
        auth=(settings.telerivet_api_key, ""),
    )
    r.raise_for_status()
    return {"provider_id": str(r.json().get("id", ""))}
