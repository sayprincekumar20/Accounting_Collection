"""Starts one outbound call through Vapi. The only module that talks to Vapi; it asks the outbound lock first."""

from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed

BASE = "https://api.vapi.ai"


def start_call(
    settings: Settings, *, number: str, name: str, variables: dict[str, Any], http: Any = None
) -> dict[str, Any]:
    """Raises OutboundDisabled while the lock is on, RuntimeError when unconfigured, httpx errors on a failed request."""
    ensure_allowed("voice", settings)
    if not (settings.vapi_api_key and settings.vapi_assistant_id and settings.vapi_phone_number_id):
        raise RuntimeError("VAPI_API_KEY, VAPI_ASSISTANT_ID and VAPI_PHONE_NUMBER_ID must all be set")
    r = (http or httpx.Client(timeout=20)).post(
        f"{BASE}/call",
        json={
            "assistantId": settings.vapi_assistant_id,
            "phoneNumberId": settings.vapi_phone_number_id,
            "customer": {"number": number, "name": name[:40]},
            "assistantOverrides": {"variableValues": variables},
        },
        headers={"Authorization": f"Bearer {settings.vapi_api_key}"},
    )
    r.raise_for_status()
    return {"call_id": str(r.json().get("id") or "")}
