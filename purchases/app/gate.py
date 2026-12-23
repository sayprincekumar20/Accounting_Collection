"""The shared Zoho gate for this service. Unlike rgf-core, Purchases has no in-process fallback: if the gate database
cannot be reached, Purchases makes no Zoho call at all (it never risks the budget collections depends on)."""

from functools import lru_cache

from app.config import get_settings
from app.zoho_gate import SharedGate


@lru_cache
def get_gate() -> SharedGate:
    s = get_settings()
    if not s.zoho_gate_url.strip():
        raise RuntimeError("ZOHO_GATE_URL is not set: Purchases does not call Zoho without the shared gate")
    return SharedGate(
        s.zoho_gate_url.strip(),
        org_id=s.zoho_org_id,
        service=s.zoho_gate_service,
        minute_limit=s.zoho_gate_minute_limit,
        day_limit=s.zoho_gate_day_limit,
    )


def routine_call_cap(client, keep: int) -> int | None:
    """The client's call count at which routine work stops, so the last `keep` of today's Purchases calls stay free.
    None without a day limit (ZOHO_GATE_DAY_LIMIT)."""
    s = get_settings()
    if s.zoho_gate_day_limit <= 0 or keep <= 0:
        return None
    gate = get_gate()
    used = next((u.day for u in gate.usage() if u.scope == gate.svc), 0)
    return client.calls + max(0, s.zoho_gate_day_limit - keep - used)


def import_call_cap(client) -> int | None:
    """Imports by hand: leave WEBHOOK_RESERVE for webhooks and, while the schedule is on, SCHEDULE_RESERVE for the
    nightly catch-up."""
    s = get_settings()
    keep = s.webhook_reserve + (s.schedule_reserve if s.schedule_enabled else 0)
    return routine_call_cap(client, keep)


def sweep_call_cap(client) -> int | None:
    """Nightly / weekly runs: leave WEBHOOK_RESERVE for webhooks."""
    return routine_call_cap(client, get_settings().webhook_reserve)
