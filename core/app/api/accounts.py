"""CRM account fields and the filter lookups. Read-only toward Zoho: the account list is pushed in by a job that
reads Zoho; nothing here calls Zoho or sends a message."""

from collections import Counter
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import zoho as zoho_api
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.accounts import UNSET, match_account, name_key, passes
from app.models import AuditLog, CrmAccount, N8nRow
from app.security import acting_user, require_service
from app.switch_gate import require_core_or_dry_run
from app.zoho_client import ZohoError, direct_enabled

router = APIRouter(prefix="/v1", tags=["accounts"], dependencies=[Depends(require_service)])
SWITCH = "wave2.zoho_sync"


class AccountIn(BaseModel):
    id: str = Field(max_length=40)
    Account_Name: str = Field(max_length=300)
    Customer_Status: str | None = None
    Channel: str | None = None
    Sub_Channel: str | None = None
    Account_Level: str | None = None
    Bill_to_parent: bool | None = None
    Parent_Account: Any = None
    Collection_Schedule: list[Any] = Field(default_factory=list)
    Modified_Time: str | None = None
    Credit_Terms: str | None = None
    Credit_Limit: float | None = None
    Industry: str | None = None
    Owner: Any = None


class ImportRequest(BaseModel):
    accounts: list[AccountIn] = Field(max_length=20000)
    # True = the list is the whole of Zoho's Accounts: accounts that are not in it are removed here too.
    complete: bool = False
    dry_run: bool = False


def _parent_id(value: Any) -> str | None:
    return str(value["id"]) if isinstance(value, dict) and value.get("id") else None


def _parent(value: Any) -> str | None:
    if isinstance(value, dict):
        return value.get("name")
    return value or None


def _store(
    session: Session, accounts: list[AccountIn], complete: bool, user: str, source: str
) -> dict[str, Any]:
    for a in accounts:
        session.merge(CrmAccount(
            zoho_id=a.id, name=a.Account_Name, name_key=name_key(a.Account_Name), customer_status=a.Customer_Status,
            channel=a.Channel, sub_channel=a.Sub_Channel, account_level=a.Account_Level, bill_to_parent=a.Bill_to_parent,
            parent_account=_parent(a.Parent_Account), parent_account_id=_parent_id(a.Parent_Account), collection_schedule=a.Collection_Schedule,
            modified_time=a.Modified_Time, credit_terms=a.Credit_Terms, credit_limit=a.Credit_Limit,
            industry=a.Industry, owner_name=_parent(a.Owner),
        ))  # fmt: skip
    removed = 0
    if complete:
        keep = [a.id for a in accounts]
        removed = session.execute(delete(CrmAccount).where(CrmAccount.zoho_id.not_in(keep))).rowcount or 0
    session.add(AuditLog(actor=user, action="accounts.import", subject_type="crm_accounts",
                         detail={"count": len(accounts), "removed": removed, "complete": complete, "source": source}))  # fmt: skip
    try:
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(
            status_code=500, detail=f"Saving failed: {type(exc).__name__}: {str(exc)[:300]}"
        ) from exc
    return {"imported": len(accounts), "removed": removed}


@router.post("/accounts/import")
def import_accounts(
    body: ImportRequest, session: Session = Depends(get_session), user: str = Depends(acting_user)
) -> dict[str, Any]:
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    if body.dry_run:
        return {"dry_run": True, "would_import": len(body.accounts)}
    return _store(session, body.accounts, body.complete, user, "import")


def get_feed_client() -> httpx.Client:
    return httpx.Client(timeout=120)


class SyncRequest(BaseModel):
    dry_run: bool = False


@router.post("/accounts/sync")
def sync_accounts(
    body: SyncRequest, session: Session = Depends(get_session), user: str = Depends(acting_user),
    settings: Settings = Depends(get_settings), http: httpx.Client = Depends(get_feed_client),
) -> dict[str, Any]:  # fmt: skip
    """Reads the whole Account list from the read-only n8n feed (workflow 36) and stores it. Never writes to Zoho."""
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    if direct_enabled(settings):
        try:
            accounts = [AccountIn.model_validate(a) for a in zoho_api.zoho_factory(settings).accounts()]
        except (httpx.HTTPError, ZohoError, ValueError) as exc:
            raise HTTPException(status_code=502, detail=f"Zoho could not be read: {str(exc)[:150]}") from exc
        feed = {"complete": True}
    else:
        if not settings.accounts_feed_secret:
            raise HTTPException(status_code=503, detail="ACCOUNTS_FEED_SECRET is not configured")
        try:
            res = http.post(f"{settings.n8n_webhook_base.rstrip('/')}/accounts-feed",
                            headers={"x-feed-secret": settings.accounts_feed_secret}, json={})  # fmt: skip
            res.raise_for_status()
            feed = res.json()
            accounts = [AccountIn.model_validate(a) for a in feed["accounts"]]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise HTTPException(
                status_code=502, detail=f"The accounts feed could not be read: {str(exc)[:150]}"
            ) from exc
    complete = bool(feed.get("complete"))
    existing = session.scalar(select(func.count()).select_from(CrmAccount)) or 0
    if complete and existing and len(accounts) < existing * 0.5:
        raise HTTPException(status_code=409, detail=f"The feed has {len(accounts)} accounts but {existing} are stored: refusing to drop more than half")  # fmt: skip
    if body.dry_run:
        return {"dry_run": True, "would_import": len(accounts), "complete": complete, "stored_now": existing}
    return _store(session, accounts, complete, user, "feed") | {"complete": complete}


def _accounts(session: Session) -> list[dict[str, Any]]:
    return [
        {"zoho_id": a.zoho_id, "name": a.name, "name_key": a.name_key, "customer_status": a.customer_status,
         "channel": a.channel, "sub_channel": a.sub_channel, "account_level": a.account_level}
        for a in session.scalars(select(CrmAccount))
    ]  # fmt: skip


def _index(accounts: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_key: dict[str, list[dict[str, Any]]] = {}
    for a in accounts:
        by_key.setdefault(a["name_key"], []).append(a)
    return by_key


@router.get("/accounts/options")
def options(session: Session = Depends(get_session)) -> dict[str, Any]:
    """The values for the four filter dropdowns, with how many accounts have each."""
    accounts = _accounts(session)

    def count(field: str) -> list[dict[str, Any]]:
        c = Counter(a[field] or (UNSET if field == "customer_status" else None) for a in accounts)
        c.pop(None, None)
        return [{"value": k, "accounts": n} for k, n in sorted(c.items())]

    return {
        "accounts": len(accounts), "channel": count("channel"), "sub_channel": count("sub_channel"),
        "status": count("customer_status"), "level": count("account_level"),
    }  # fmt: skip


@router.get("/accounts/filter")
def filter_clients(
    channel: list[str] = Query(default_factory=list), sub_channel: list[str] = Query(default_factory=list),
    status: list[str] = Query(default_factory=list), level: list[str] = Query(default_factory=list),
    session: Session = Depends(get_session),
) -> dict[str, Any]:  # fmt: skip
    """client_ids of the dashboard clients whose CRM account passes every filter that is set (match by company name)."""
    f = {"channel": channel, "sub_channel": sub_channel, "status": status, "level": level}
    by_key = _index(_accounts(session))
    rows = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "clients"))]
    ids, unmatched = [], 0
    for row in rows:
        account = match_account(row, by_key)
        unmatched += account is None
        if passes(account, f):
            ids.append(row.get("client_id"))
    return {"client_ids": ids, "matched": len(rows) - unmatched, "unmatched": unmatched, "clients": len(rows)}


class ClientRef(BaseModel):
    client_id: str = Field(max_length=250)
    client_name: str = Field(default="", max_length=300)
    parent_name: str = Field(default="", max_length=300)


class MatchRequest(BaseModel):
    clients: list[ClientRef] = Field(max_length=10000)
    channel: list[str] = Field(default_factory=list)
    sub_channel: list[str] = Field(default_factory=list)
    status: list[str] = Field(default_factory=list)
    level: list[str] = Field(default_factory=list)


@router.post("/accounts/match")
def match_clients(body: MatchRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Same as GET /accounts/filter, but for the clients the screen is showing (sent by the caller), so it does not
    depend on the backend's own copy of the clients table."""
    f = {"channel": body.channel, "sub_channel": body.sub_channel, "status": body.status, "level": body.level}
    by_key = _index(_accounts(session))
    ids, unmatched = [], 0
    for c in body.clients:
        account = match_account(c.model_dump(), by_key)
        unmatched += account is None
        if passes(account, f):
            ids.append(c.client_id)
    return {"client_ids": ids, "matched": len(body.clients) - unmatched, "unmatched": unmatched, "clients": len(body.clients)}  # fmt: skip
