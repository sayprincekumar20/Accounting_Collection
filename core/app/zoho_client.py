"""Direct, read-only connection to Zoho (Inventory invoices, CRM accounts) with the backend's own API client.

Replaces the n8n read-only feeds (workflows 36 and 37) once ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET and ZOHO_REFRESH_TOKEN
are set. Only GET requests (and the token refresh) are ever made: nothing here can change a record in Zoho.
"""

import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from app.config import Settings

INVOICE_FILTERS = ("Status.Unpaid", "Status.OverDue", "Status.PartiallyPaid")
ACCOUNT_FIELDS = (
    "Account_Name,Customer_Status,Channel,Sub_Channel,Account_Level,Parent_Account,Collection_Schedule,"
    "Modified_Time,Credit_Terms,Credit_Limit,Industry,Owner,Bill_to_parent"
)
CONTACT_FIELDS = "Full_Name,Mobile,Phone,Email,Contact_of,Account_Primary_Contact,Modified_Time,Account_Name"
MAX_PAGES = 120


class ZohoError(Exception):
    pass


def direct_enabled(settings: Settings) -> bool:
    return bool(settings.zoho_client_id and settings.zoho_client_secret and settings.zoho_refresh_token)


class RateGate:
    """Keeps every Zoho call in this process under `limit` per rolling `window` seconds (Zoho allows 100 a minute).
    One gate is shared by all clients, so the sync, the reply agent and the engine count against the same budget."""

    def __init__(
        self,
        limit: int = 90,
        window: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.limit, self.window, self.clock, self.sleep = max(1, limit), window, clock, sleep
        self._stamps: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self._lock:
                now = self.clock()
                while self._stamps and now - self._stamps[0] >= self.window:
                    self._stamps.popleft()
                if len(self._stamps) < self.limit:
                    self._stamps.append(now)
                    return
                delay = self.window - (now - self._stamps[0])
            self.sleep(max(delay, 0.05))


_GATE: RateGate | None = None
RETRY_WAITS = (10.0, 30.0, 60.0)  # when Zoho still answers 429: wait, then try again, at most three times


def shared_gate(settings: Settings):
    """The process-wide gate. With ZOHO_GATE_URL set, the budget is shared with every other service that calls the
    same Zoho organisation (see app/zoho_gate.py); without it, the in-process gate as before."""
    global _GATE
    if _GATE is None:
        local = RateGate(limit=settings.zoho_calls_per_minute)
        if settings.zoho_gate_url.strip():
            from app.zoho_gate import FallbackGate, SharedGate

            _GATE = FallbackGate(
                SharedGate(
                    settings.zoho_gate_url.strip(),
                    org_id=settings.zoho_org_id,
                    service=settings.zoho_gate_service,
                    minute_limit=settings.zoho_gate_minute_limit,
                    day_limit=settings.zoho_gate_day_limit,
                ),
                local,
            )
        else:
            _GATE = local
    return _GATE


class ZohoClient:
    _shared_token: dict[
        str, tuple[str, float]
    ] = {}  # refresh token -> (access token, expiry); Zoho limits refreshes

    def __init__(self, settings: Settings, http: httpx.Client | None = None, gate: RateGate | None = None):
        self.s = settings
        self.http = http or httpx.Client(timeout=60)
        self.gate = gate or shared_gate(settings)

    def _slot(self) -> None:
        """One Zoho call slot from the gate; a used-up daily budget becomes an ordinary ZohoError for callers."""
        from app.zoho_gate import ZohoBudgetExhausted

        try:
            self.gate.wait()
        except ZohoBudgetExhausted as exc:
            raise ZohoError(f"Zoho budget: {exc}") from exc

    def _access_token(self) -> str:
        cached = self._shared_token.get(self.s.zoho_refresh_token)
        if cached and time.time() < cached[1] - 60:
            return cached[0]
        self._slot()
        res = self.http.post(
            f"{self.s.zoho_accounts_url.rstrip('/')}/oauth/v2/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.s.zoho_refresh_token,
                "client_id": self.s.zoho_client_id,
                "client_secret": self.s.zoho_client_secret,
            },
        )
        body = res.json() if res.content else {}
        if res.status_code != 200 or "access_token" not in body:
            raise ZohoError(f"Zoho refused the token request: {str(body.get('error', res.status_code))[:80]}")
        self._shared_token[self.s.zoho_refresh_token] = (
            body["access_token"],
            time.time() + float(body.get("expires_in", 3600)),
        )
        return body["access_token"]

    def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(len(RETRY_WAITS) + 1):
            self._slot()
            res = self.http.get(
                url, params=params, headers={"Authorization": f"Zoho-oauthtoken {self._access_token()}"}
            )
            if res.status_code != 429:
                break
            if attempt == len(RETRY_WAITS):
                raise ZohoError("Zoho rate limit: still refusing after three waits")
            try:
                wait = float(res.headers.get("Retry-After", ""))
            except ValueError:
                wait = RETRY_WAITS[attempt]
            self.gate.sleep(min(max(wait, 1.0), 120.0))
        if res.status_code == 204:
            return {}
        if res.status_code != 200:
            raise ZohoError(f"Zoho answered {res.status_code} for {url.rsplit('/', 1)[-1]}")
        return res.json()

    READ_PATHS = ("invoices", "customerpayments", "creditnotes")

    def inventory_read(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """One read-only Zoho Inventory GET for the reply agent. Only invoices, payments and credit notes."""
        head = path.strip("/").split("/")[0]
        if head not in self.READ_PATHS:
            raise ZohoError(f"path not allowed for reading: {head}")
        query = {"organization_id": self.s.zoho_org_id, **(params or {})}
        return self._get(f"{self.s.zoho_inventory_url.rstrip('/')}/inventory/v1/{path.strip('/')}", query)

    def open_invoices(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Every unpaid, overdue and partly paid invoice, page by page: (filter, invoice)."""
        url = f"{self.s.zoho_inventory_url.rstrip('/')}/inventory/v1/invoices"
        for flt in INVOICE_FILTERS:
            for page in range(1, MAX_PAGES + 1):
                data = self._get(
                    url,
                    {"organization_id": self.s.zoho_org_id, "filter_by": flt, "per_page": 200, "page": page},
                )
                for inv in data.get("invoices", []):
                    yield flt, inv
                if not (data.get("page_context") or {}).get("has_more_page"):
                    break
            else:
                raise ZohoError(f"{flt}: more than {MAX_PAGES} pages, stopped")

    def accounts(self) -> list[dict[str, Any]]:
        """Every CRM Account (the page token lets Zoho go past 2,000 records)."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/Accounts"
        out: list[dict[str, Any]] = []
        params: dict[str, Any] = {"fields": ACCOUNT_FIELDS, "per_page": 200}
        for _ in range(MAX_PAGES):
            data = self._get(url, params)
            out.extend(data.get("data", []))
            info = data.get("info") or {}
            if not info.get("more_records"):
                return out
            params = {**params, "page_token": info.get("next_page_token")}
        raise ZohoError(f"Accounts: more than {MAX_PAGES} pages, stopped")

    def account_field_readable(self, api_name: str) -> bool:
        """True when Zoho returns this field on Accounts. Needs only the modules scope the sync already has:
        Zoho answers 400 for a field that does not exist."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/Accounts"
        try:
            self._get(url, {"fields": f"id,{api_name}", "per_page": 1})
        except ZohoError as exc:
            if "400" in str(exc):
                return False
            raise
        return True

    def account_field_names(self) -> set[str]:
        """API names of every field of the CRM Accounts module (read-only metadata)."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/settings/fields"
        return {str(f.get("api_name")) for f in self._get(url, {"module": "Accounts"}).get("fields", [])}

    def contacts(self) -> list[dict[str, Any]]:
        """Every CRM Contact (page token, like the accounts)."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/Contacts"
        out: list[dict[str, Any]] = []
        params: dict[str, Any] = {"fields": CONTACT_FIELDS, "per_page": 200}
        for _ in range(MAX_PAGES):
            data = self._get(url, params)
            out.extend(data.get("data", []))
            info = data.get("info") or {}
            if not info.get("more_records"):
                return out
            params = {**params, "page_token": info.get("next_page_token")}
        raise ZohoError(f"Contacts: more than {MAX_PAGES} pages, stopped")

    def users(self) -> list[dict[str, Any]]:
        """Every CRM user, inactive ones too (id, full name): a person who left can still own clients."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/users"
        out: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._get(url, {"type": "AllUsers", "per_page": 200, "page": page})
            out.extend(data.get("users", []))
            if not (data.get("info") or {}).get("more_records"):
                return out
        raise ZohoError(f"Users: more than {MAX_PAGES} pages, stopped")

    def user_group_names(self, user_id: str) -> list[str]:
        """The names of the CRM user groups this user belongs to (none: an empty list)."""
        url = f"{self.s.zoho_crm_url.rstrip('/')}/crm/v6/users/{user_id}/actions/associated_groups"
        names: list[str] = []
        for page in range(1, 20):
            data = self._get(url, {"per_page": 200, "page": page})
            names.extend(str(g.get("name") or "") for g in data.get("user_groups", []))
            if not (data.get("info") or {}).get("more_records"):
                break
        return names

    def inventory_customer(self, customer_id: str) -> dict[str, Any]:
        """One Inventory customer: its CRM links (zcrm_contact_id, zcrm_account_id) and payment terms."""
        url = f"{self.s.zoho_inventory_url.rstrip('/')}/inventory/v1/contacts/{customer_id}"
        return (self._get(url, {"organization_id": self.s.zoho_org_id}).get("contact")) or {}
