"""SMS and Viber through the Telerivet gateway. The reply goes out on the same route the client wrote on."""

from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed

BASE = "https://api.telerivet.com/v1"


def send_text(settings: Settings, *, channel: str, phone: str, text: str, http: Any = None) -> dict[str, Any]:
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
    r = client.post(
        f"{BASE}/projects/{project}/messages/send",
        json={"to_number": f"+{phone.lstrip('+')}", "content": text, "route_id": route},
        auth=(settings.telerivet_api_key, ""),
    )
    r.raise_for_status()
    return {"provider_id": str(r.json().get("id", ""))}
