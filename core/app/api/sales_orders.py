"""Sales Orders (phase 1, read-only): the Finance Hub's window on the RGF Sales Module.

The dashboard server calls these with the service key; this backend calls the Sales API with its own key and passes
the acting name on. Nothing here changes an order: hold, release and re-check come in phase 2.
Sales Module rules (approval, margin, credit) stay in the Sales API; this only reads and reshapes.
"""

import re
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.config import Settings, get_settings
from app.domain.sales_orders import HELD, map_customer, map_order, unwrap_list, unwrap_one
from app.sales_client import SalesClient, SalesError, sales_enabled
from app.security import require_service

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
