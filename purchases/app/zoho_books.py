"""Read-only Zoho Books client for Purchases.

Zoho Books is never changed by this service (Prince, 18 Dec 2026): this client only sends GET requests to an allowed
list of Purchases paths, plus the OAuth token refresh. tests/test_zoho_books.py fails if any other HTTP method or
path appears. The Zoho key itself should also have READ scopes only, so Zoho refuses a write even if code tried.

Every call takes a slot from the shared Zoho gate first (budget shared with rgf-core), tagged essential or routine.
"""

import time
from collections.abc import Iterator
from typing import Any

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.zoho_gate import SharedGate, ZohoBudgetExhausted

# Zoho Books paths Purchases may read (first path segment). Nothing else is reachable through this client.
READ_PATHS = {
    "contacts",  # vendors: contact_type=vendor
    "items",
    "chartofaccounts",
    "settings",  # settings/taxes, settings/paymentterms, settings/currencies
    "purchaseorders",
    "purchasereceives",
    "bills",
    "expenses",
    "recurringexpenses",
    "recurringbills",
    "vendorpayments",
    "vendorcredits",
}
PER_PAGE = 200
MAX_PAGES = 500
RETRY_WAITS = (10.0, 30.0, 60.0)


class ZohoBooksError(Exception):
    pass


class ZohoBooksClient:
    _token: dict[str, tuple[str, float]] = {}  # refresh token -> (access token, expiry)

    def __init__(self, settings: Settings, gate: SharedGate, http: httpx.Client | None = None):
        if not (settings.zoho_client_id and settings.zoho_client_secret and settings.zoho_refresh_token):
            raise ZohoBooksError("Zoho Books key is not configured")
        self.s = settings
        self.gate = gate
        self.http = http or httpx.Client(timeout=60)
        self.calls = 0  # calls made by this client (for pur_sync_runs.calls_used)

    def _slot(self, priority: str) -> None:
        try:
            self.gate.wait(priority)
        except ZohoBudgetExhausted as exc:
            raise ZohoBooksError(f"Zoho budget: {exc}") from exc
        except SQLAlchemyError as exc:  # no gate = no Zoho call (Purchases never calls Zoho uncounted)
            reason = str(getattr(exc, "orig", exc)).strip().splitlines()[-1][:200]
            raise ZohoBooksError(f"Zoho gate unavailable (check ZOHO_GATE_URL): {reason}") from exc
        self.calls += 1

    def _access_token(self, priority: str) -> str:
        cached = self._token.get(self.s.zoho_refresh_token)
        if cached and time.time() < cached[1] - 60:
            return cached[0]
        self._slot(priority)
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
            raise ZohoBooksError(
                f"Zoho refused the token request: {str(body.get('error', res.status_code))[:80]}"
            )
        self._token[self.s.zoho_refresh_token] = (
            body["access_token"],
            time.time() + float(body.get("expires_in", 3600)),
        )
        return body["access_token"]

    def get(
        self, path: str, params: dict[str, Any] | None = None, priority: str = "routine"
    ) -> dict[str, Any]:
        """One GET on an allowed Zoho Books path. 429 is waited out (at most three times)."""
        clean = path.strip("/")
        if clean.split("/")[0] not in READ_PATHS or ".." in clean:
            raise ZohoBooksError(f"path not allowed for reading: {clean.split('/')[0]}")
        url = f"{self.s.zoho_books_url.rstrip('/')}/books/v3/{clean}"
        query = {"organization_id": self.s.zoho_org_id, **(params or {})}
        for attempt in range(len(RETRY_WAITS) + 1):
            token = self._access_token(priority)
            self._slot(priority)
            res = self.http.get(url, params=query, headers={"Authorization": f"Zoho-oauthtoken {token}"})
            if res.status_code != 429:
                break
            if attempt == len(RETRY_WAITS):
                raise ZohoBooksError("Zoho rate limit: still refusing after three waits")
            try:
                wait = float(res.headers.get("Retry-After", ""))
            except ValueError:
                wait = RETRY_WAITS[attempt]
            self.gate.sleep(min(max(wait, 1.0), 120.0))
        if res.status_code == 404:
            raise ZohoBooksError(f"not found in Zoho: {clean}")
        if res.status_code != 200:
            raise ZohoBooksError(f"Zoho answered {res.status_code} for {clean.split('/')[0]}")
        body = res.json()
        if body.get("code", 0) != 0:
            raise ZohoBooksError(f"Zoho error {body.get('code')}: {str(body.get('message'))[:120]}")
        return body

    def pages(
        self, path: str, key: str, params: dict[str, Any] | None = None, priority: str = "routine"
    ) -> Iterator[tuple[int, list[dict[str, Any]]]]:
        """List pages of 200: (page number, records). The caller saves its checkpoint after each page."""
        start = int((params or {}).get("page", 1))
        for page in range(start, MAX_PAGES + 1):
            data = self.get(path, {**(params or {}), "page": page, "per_page": PER_PAGE}, priority)
            records = data.get(key, [])
            yield page, records
            # Zoho's has_more_page is not reliable on every list (chartofaccounts said "no more" after page 2 while
            # page 3 held 55 accounts, 21 Dec 2026). A full page always means: ask for the next one.
            more = (data.get("page_context") or {}).get("has_more_page") or len(records) >= PER_PAGE
            if not more:
                return
        raise ZohoBooksError(f"{path}: more than {MAX_PAGES} pages, stopped")
