"""The only code in this service that can change Zoho Books (Prince, 23 Dec 2026: step 1, draft bills only).

Two requests exist and no others: create a bill (POST bills) and update a bill (PUT bills/<id>). There is no submit,
approve, pay, void or delete here, on purpose; tests/test_bill_writes.py fails if one appears. It uses its own Zoho
key (ZOHO_BILLS_REFRESH_TOKEN) and the shared gate, like every other Zoho call of this service.

Nothing is retried here. What happened is told apart instead, because sending a create twice makes two bills:
- NotSent: Zoho certainly does not have it (no budget, no connection, "too many requests").
- Refused: Zoho answered no.
- Unclear: it was sent and no clear answer came back. The caller must look in Zoho before trying again.
"""

import re
from typing import Any

import httpx

from app.config import Settings
from app.zoho_books import ZohoBooksClient, ZohoBooksError
from app.zoho_gate import SharedGate


class NotSent(Exception):
    pass


class Refused(Exception):
    pass


class Unclear(Exception):
    pass


class BillWriter:
    def __init__(self, settings: Settings, gate: SharedGate, http: httpx.Client | None = None):
        if not settings.zoho_bills_refresh_token.strip():
            raise NotSent("The Zoho key for draft bills is not set (ZOHO_BILLS_REFRESH_TOKEN)")
        own_key = settings.model_copy(
            update={"zoho_refresh_token": settings.zoho_bills_refresh_token.strip()}
        )
        self.client = ZohoBooksClient(own_key, gate, http)

    def create(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._send(None, body)

    def update(self, bill_id: str, body: dict[str, Any]) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9]{1,40}", bill_id):
            raise NotSent("bad bill id")
        return self._send(bill_id, body)

    def _send(self, bill_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        c = self.client
        try:
            token = c._access_token("essential")
            c._slot("essential")
        except ZohoBooksError as exc:
            raise NotSent(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise NotSent("Zoho sign-in could not be reached") from exc
        url = f"{c.s.zoho_books_url.rstrip('/')}/books/v3/bills"
        args: dict[str, Any] = {
            "params": {"organization_id": c.s.zoho_org_id},
            "headers": {"Authorization": f"Zoho-oauthtoken {token}"},
            "json": body,
        }
        try:
            res = c.http.put(f"{url}/{bill_id}", **args) if bill_id else c.http.post(url, **args)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise NotSent("Zoho Books could not be reached") from exc
        except httpx.HTTPError as exc:
            raise Unclear("The connection to Zoho Books was lost while saving") from exc
        if res.status_code == 429:
            raise NotSent("Zoho Books is busy (too many requests). Try again in a minute.")
        if res.status_code >= 500:
            raise Unclear(f"Zoho Books answered {res.status_code} while saving")
        try:
            answer = res.json()
        except ValueError as exc:
            raise Unclear("Zoho Books gave no readable answer") from exc
        if res.status_code in (401, 403):
            raise Refused(
                "Zoho Books does not let the Finance Hub's key save bills "
                f"(needs ZohoBooks.bills.CREATE and UPDATE): {str(answer.get('message', ''))[:160]}"
            )
        if res.status_code >= 400 or answer.get("code", 0) != 0:
            raise Refused(str(answer.get("message") or f"Zoho answered {res.status_code}")[:400])
        bill = answer.get("bill")
        if not isinstance(bill, dict) or not bill.get("bill_id"):
            raise Unclear("Zoho Books said yes but sent no bill back")
        return bill
