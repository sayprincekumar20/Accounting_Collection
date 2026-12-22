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


def import_call_cap(client) -> int | None:
    """For imports by hand: the client's call count at which to stop, so the last SCHEDULE_RESERVE of today's
    Purchases calls stay free for the nightly catch-up. None when there is nothing to keep (schedule off, no day
    limit)."""
    s = get_settings()
    if not s.schedule_enabled or s.schedule_reserve <= 0 or s.zoho_gate_day_limit <= 0:
        return None
    gate = get_gate()
    used = next((u.day for u in gate.usage() if u.scope == gate.svc), 0)
    return client.calls + max(0, s.zoho_gate_day_limit - s.schedule_reserve - used)
