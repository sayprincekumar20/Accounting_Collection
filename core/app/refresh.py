"""Automatic refresh: the backend reloads the Zoho accounts and open invoices by itself (replaces n8n's scheduled fetch).

Off unless AUTO_REFRESH_HOURS is set above 0. Each run calls this backend's own sync endpoints, so it follows the same
rules as a manual run: nothing happens while wave2.zoho_sync is not on `core`, a feed that looks wrong is refused, and
every run is in the audit log. It never writes to Zoho and never sends anything.
"""

import asyncio
import logging
from urllib.parse import quote

import httpx

from app.config import get_settings

log = logging.getLogger("refresh")
ACTOR = "automatic refresh"


def run_once(
    base: str | None = None, key: str | None = None, http: httpx.Client | None = None
) -> dict[str, str]:
    settings = get_settings()
    base = base or settings.core_local_url
    headers = {
        "X-API-Key": key if key is not None else settings.service_api_key,
        "X-Acting-User": quote(ACTOR),
    }
    client = http or httpx.Client(timeout=1200)
    out: dict[str, str] = {}
    for name, path in (
        ("accounts", "/v1/accounts/sync"),
        ("invoices", "/v1/invoices/sync"),
        ("contacts", "/v1/contacts/sync"),
        ("sales_team", "/v1/sales-team/sync"),
    ):
        try:
            res = client.post(f"{base}{path}", json={"dry_run": False}, headers=headers)
            out[name] = f"{res.status_code} {res.text[:200]}"
        except httpx.HTTPError as exc:
            out[name] = f"failed: {str(exc)[:150]}"
        log.info("refresh %s: %s", name, out[name])
    return out


async def loop(hours: float) -> None:
    await asyncio.sleep(120)  # let the server finish starting
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:  # never let the loop die
            log.exception("refresh run crashed")
        await asyncio.sleep(hours * 3600)
