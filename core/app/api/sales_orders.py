"""Sales Orders on AR hold: the Finance Hub's window on the RGF Sales Module.

The dashboard server calls these with the service key; this backend calls the Sales API with its own key and passes
the acting name on. The AR team sees the orders the Sales Platform held for an overdue balance and can do two things:
release one (with a reason) or re-check the balance. Nothing else changes an order (no edit, confirm or void here).
Sales Module rules stay in the Sales API: an action is sent only when the order's own allowed actions include it.
"""

import re
import uuid
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.domain.sales_orders import HELD, map_customer, map_order, unwrap_list, unwrap_one
from app.models import AuditLog
from app.sales_client import SalesClient, SalesError, sales_enabled
from app.security import acting_user, require_service

router = APIRouter(prefix="/v1/sales", tags=["sales-orders"], dependencies=[Depends(require_service)])

ORDER_ID = re.compile(r"^[\w-]{1,64}$")
SAFE = re.compile(r"^[\w .,@&'()/+-]{0,80}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SORTS = {"order_date", "delivery_date", "total", "status", "customer_name", "so_ref", "MODIFIEDTIME"}


def sales_factory(settings: Settings) -> SalesClient:
    return SalesClient(settings)


def _client(settings: Settings) -> SalesClient:
    if not sales_enabled(settings):
        raise HTTPException(
            status_code=503, detail="The Sales Platform is not connected (SALES_API_URL, SALES_API_KEY)"
        )
    return sales_factory(settings)


def _acting(x_acting_user: str | None) -> str:
    return unquote(x_acting_user or "").strip()[:80]


def _read(client: SalesClient, path: str, params: dict[str, Any] | None, acting: str) -> Any:
    try:
        return client.get(path, params, acting)
    except SalesError as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail="Not found in the Sales Platform") from exc
        if exc.status in (401, 403):
            raise HTTPException(
                status_code=502, detail="The Sales Platform refused the integration key"
            ) from exc
        raise HTTPException(status_code=502, detail=f"Sales Platform: {str(exc)[:150]}") from exc


def _clean(v: str | None, pattern: re.Pattern[str], name: str) -> str | None:
    if v in (None, ""):
        return None
    if not pattern.match(v):
        raise HTTPException(status_code=400, detail=f"{name} is not valid")
    return v


@router.get("/status")
def status(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Is the Sales Platform connected? Never calls it, so the page can show 'not connected' without waiting."""
    return {"configured": sales_enabled(settings)}


@router.get("/me")
def me(
    settings: Settings = Depends(get_settings), x_acting_user: str | None = Header(default=None)
) -> dict[str, Any]:
    """Who the integration is in the Sales Platform and what it may do there (proves the key works)."""
    body = _read(_client(settings), "/me", None, _acting(x_acting_user))
    perms = body.get("permissions") if isinstance(body, dict) else None
    return {"connected": True, "permissions": perms if isinstance(perms, dict) else {}}


@router.get("/orders")
def orders(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    delivery_from: str | None = Query(default=None),
    delivery_to: str | None = Query(default=None),
    sort: str | None = Query(default=None),
    dir: str | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=500),
    settings: Settings = Depends(get_settings),
    x_acting_user: str | None = Header(default=None),
) -> dict[str, Any]:
    params = {
        "status": _clean(status, re.compile(r"^[a-z_]{1,20}$"), "status"),
        "q": _clean(q, SAFE, "q"),
        "channel": _clean(channel, SAFE, "channel"),
        "delivery_from": _clean(delivery_from, DATE, "delivery_from"),
        "delivery_to": _clean(delivery_to, DATE, "delivery_to"),
        "sort": sort if sort in SORTS else None,
        "dir": dir if dir in ("asc", "desc") else None,
        "page": page,
    }
    body = _read(_client(settings), "/orders", params, _acting(x_acting_user))
    rows, total = unwrap_list(body)
    items = [map_order(r) for r in rows]
    for o in items:
        o.pop("lines", None)  # the list stays light; the detail has the lines
    return {"items": items, "page": page, "total": total}


@router.get("/held")
def held(
    page: int = Query(default=1, ge=1, le=500),
    settings: Settings = Depends(get_settings),
    x_acting_user: str | None = Header(default=None),
) -> dict[str, Any]:
    """Orders on credit hold, with the hold reason and the AR snapshot: the credit-control view."""
    body = _read(_client(settings), "/orders", {"status": HELD, "page": page}, _acting(x_acting_user))
    rows, total = unwrap_list(body)
    items = [map_order(r) for r in rows]
    for o in items:
        o.pop("lines", None)
    return {"items": [o for o in items if o["status"] == HELD], "page": page, "total": total}


@router.get("/orders/{order_id}")
def order(
    order_id: str,
    settings: Settings = Depends(get_settings),
    x_acting_user: str | None = Header(default=None),
) -> dict[str, Any]:
    if not ORDER_ID.match(order_id):
        raise HTTPException(status_code=400, detail="order id is not valid")
    body = _read(_client(settings), f"/orders/{order_id}", None, _acting(x_acting_user))
    raw = unwrap_one(body)
    if not raw:
        raise HTTPException(status_code=404, detail="Not found in the Sales Platform")
    return {"order": map_order(raw)}


@router.get("/orders/{order_id}/attachments")
def attachments(
    order_id: str,
    settings: Settings = Depends(get_settings),
    x_acting_user: str | None = Header(default=None),
) -> dict[str, Any]:
    if not ORDER_ID.match(order_id):
        raise HTTPException(status_code=400, detail="order id is not valid")
    body = _read(_client(settings), f"/orders/{order_id}/attachments", None, _acting(x_acting_user))
    rows, _ = unwrap_list(body)
    keep = ("key", "name", "file_name", "fileName", "size", "uploaded_at", "uploadedAt")
    return {"items": [{k: r[k] for k in keep if k in r} for r in rows]}


@router.get("/customers")
def customers(
    q: str = Query(min_length=3, max_length=80),
    settings: Settings = Depends(get_settings),
    x_acting_user: str | None = Header(default=None),
) -> dict[str, Any]:
    """Customer search, at least 3 characters as in the Sales Platform."""
    _clean(q, SAFE, "q")
    body = _read(_client(settings), "/customers", {"q": q}, _acting(x_acting_user))
    rows, _ = unwrap_list(body)
    return {"items": [map_customer(r) for r in rows]}


# The two AR actions, by the name the Sales API uses in an order's allowedOrderActions and in its path.
ACTIONS = {"release": "release", "recheck-balance": "recheck-balance"}


class ReleaseBody(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


def _order_now(client: SalesClient, order_id: str, user: str) -> dict[str, Any]:
    raw = unwrap_one(_read(client, f"/orders/{order_id}", None, user))
    if not raw:
        raise HTTPException(status_code=404, detail="Not found in the Sales Platform")
    return map_order(raw)


def _act(
    action: str, order_id: str, body: dict[str, Any], request: Request, session: Session, settings: Settings,
    user: str,
) -> dict[str, Any]:  # fmt: skip
    if not ORDER_ID.match(order_id):
        raise HTTPException(status_code=400, detail="order id is not valid")
    client = _client(settings)
    before = _order_now(client, order_id, user)
    allowed = before["allowed_actions"]
    if allowed is not None and action not in allowed:
        raise HTTPException(
            status_code=409,
            detail=f"The Sales Platform does not allow '{action}' on this order now (status: {before['status']})",
        )
    key = request.headers.get("idempotency-key") or uuid.uuid4().hex
    try:
        client.post(f"/orders/{order_id}/{ACTIONS[action]}", body, user, key[:80])
    except SalesError as exc:
        if exc.status in (400, 409, 422):
            raise HTTPException(status_code=409, detail=f"Sales Platform: {str(exc)[:200]}") from exc
        if exc.status == 404:
            raise HTTPException(status_code=404, detail="Not found in the Sales Platform") from exc
        if exc.status in (401, 403):
            raise HTTPException(
                status_code=502, detail="The Sales Platform refused the integration key"
            ) from exc
        raise HTTPException(status_code=502, detail=f"Sales Platform: {str(exc)[:150]}") from exc
    after = _order_now(client, order_id, user)
    session.add(
        AuditLog(
            actor=user, action=f"sales_order.{action}", subject_type="sales_order", subject_id=order_id,
            detail={"so_number": before["so_number"], "customer": before["customer_name"], **body,
                    "status_before": before["status"], "status_after": after["status"],
                    "recheck_status": after["hold"]["recheck_status"]},
            request_id=getattr(request.state, "request_id", None),
        )
    )  # fmt: skip
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()  # the action is done in the Sales Platform; a missing audit line must not hide that
    return {"order": after, "status_before": before["status"]}


@router.post("/orders/{order_id}/release")
def release(
    order_id: str, body: ReleaseBody, request: Request, session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings), user: str = Depends(acting_user),
) -> dict[str, Any]:  # fmt: skip
    """The AR team releases a held order, giving a reason. The Sales Platform moves it on (Confirmed, or For Approval
    when it still needs approval) and records who released it."""
    return _act("release", order_id, {"reason": body.reason.strip()}, request, session, settings, user)


@router.post("/orders/{order_id}/recheck-balance")
def recheck_balance(
    order_id: str, request: Request, session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings), user: str = Depends(acting_user),
) -> dict[str, Any]:  # fmt: skip
    """Asks the Sales Platform to check the customer's balance again; it releases the order itself if the customer
    has settled."""
    return _act("recheck-balance", order_id, {}, request, session, settings, user)
