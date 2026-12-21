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
