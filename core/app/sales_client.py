"""Read-only client of the RGF Sales Module API (Zoho Catalyst function `sales_order_api`).

The Finance Hub never calls the Sales Platform from the browser: the dashboard server asks this backend, and this
backend calls the Sales API with a service key and the name of the person acting. Only GET requests exist here;
hold, release and re-check come in phase 2, once the Sales team has an accounting role.
"""

from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings


class SalesError(Exception):
    """The Sales API answered with an error (status kept so the endpoint can pass on 404 and refuse the rest)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def sales_enabled(settings: Settings) -> bool:
    return bool(settings.sales_api_url.strip() and settings.sales_api_key.strip())


class SalesClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.base = settings.sales_api_url.strip().rstrip("/")
        self.headers = {
            settings.sales_api_key_header.strip() or "X-API-Key": settings.sales_api_key.strip(),
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
        }
        self.http = http or httpx.Client(timeout=settings.sales_api_timeout_seconds)

    def get(self, path: str, params: dict[str, Any] | None = None, acting: str = "") -> Any:
        """One GET, retried once when the network fails or the Sales API answers 5xx (reads are safe to repeat)."""
        headers = dict(self.headers)
        if acting:
            headers["X-Acting-User"] = quote(acting)
        url = f"{self.base}{path}"
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        last: Exception | None = None
        for _ in range(2):
            try:
                res = self.http.get(url, params=clean, headers=headers)
            except httpx.HTTPError as exc:
                last = exc
                continue
            if res.status_code >= 500:
                last = SalesError(res.status_code, f"Sales API answered {res.status_code}")
                continue
            if res.status_code >= 400:
                raise SalesError(res.status_code, _message(res))
            try:
                return res.json()
            except ValueError as exc:
                raise SalesError(502, "Sales API did not answer with JSON") from exc
        if isinstance(last, SalesError):
            raise last
        raise SalesError(502, f"Sales API not reachable: {type(last).__name__}")


def _message(res: httpx.Response) -> str:
    try:
        body = res.json()
    except ValueError:
        return f"Sales API answered {res.status_code}"
    if isinstance(body, dict):
        for key in ("message", "error", "detail"):
            if isinstance(body.get(key), str):
                return body[key][:200]
    return f"Sales API answered {res.status_code}"
