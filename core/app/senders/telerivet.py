"""SMS and Viber through the Telerivet gateway. The reply goes out on the same route the client wrote on."""

import base64
import logging
from typing import Any

import httpx

from app.config import Settings
from app.outbound import ensure_allowed

BASE = "https://api.telerivet.com/v1"
log = logging.getLogger("rgf.telerivet")


def add_to_ar_group(settings: Settings, phone: str, client: Any) -> None:
    """Viber replies are routed in Telerivet by the AR group: members reach the AI Reply Agent, everyone else the Sales
    agent. So a number AR writes to on Viber joins the group first, as n8n did. Never stops the message itself."""
    ensure_allowed("viber", settings)
    if not settings.ar_viber_group_id:
        return
    try:
        r = client.post(
            f"{BASE}/projects/{settings.telerivet_viber_project_id}/contacts",
            json={"phone_number": f"+{phone.lstrip('+')}", "add_group_ids": [settings.ar_viber_group_id]},
            auth=(settings.telerivet_api_key, ""),
        )
        r.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - the reminder matters more than the group
        _group_failed(phone, exc)


def _group_failed(phone: str, exc: Exception) -> None:
    """Shown on the dashboard: this client's Viber reply would go to the Sales agent until AR adds them by hand."""
    log.warning("viber: could not add ...%s to the AR group: %s", phone[-4:], exc)
    try:
        from sqlalchemy.orm import Session

        from app.db import get_engine
        from app.engine.alerts import raise_alert

        with Session(get_engine()) as session:
            raise_alert(
                session, key=f"viber_group:{phone}", severity="warning", category="viber",
                title=f"Viber number ending {phone[-4:]} could not be added to the AR Viber group",
                detail=f"Its Viber replies may reach the Sales agent instead of the AI Reply Agent. Reason: {str(exc)[:200]}",
                affected=f"...{phone[-4:]}",
                fix="In Telerivet (Main Sales project), add this number to the group 'AR Collections - Viber'. If every "
                "Viber send shows this, give the backend's Telerivet API key permission to edit contacts.",
            )  # fmt: skip
            session.commit()
    except Exception:  # noqa: BLE001 - no database here: the log line above is all we can do
        log.exception("viber: could not record the group alert")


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
    if channel == "viber":
        add_to_ar_group(settings, phone, client)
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
