"""Sales orders on AR hold, by webhooks both ways with the RGF Sales Platform.

- POST /v1/webhooks/sales: the Sales Platform's signed events (no service key: the signature is the proof).
- GET  /v1/sales/status, /v1/sales/orders, /v1/sales/orders/{id}: the page's data, from our own copy.
- POST /v1/sales/orders/{id}/decision: the AR team's decision, saved and sent to the Sales Platform.
Order rules stay in the Sales Platform: it applies or refuses a decision and tells us with order.decision_applied.
"""

import json
import re
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.domain.sales_orders import ACTIONS, map_order, reason_problem, signature_ok
from app.engine.sales import deliver, handle_event, new_decision, open_decision
from app.models import AuditLog, SalesDecision, SalesOrder, SalesWebhookDelivery
from app.security import acting_user, require_service

router = APIRouter(prefix="/v1/sales", tags=["sales-orders"], dependencies=[Depends(require_service)])
webhook_router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])

ORDER_ID = re.compile(r"^[\w-]{1,64}$")
SAFE = re.compile(r"^[\w .,@&'()/+-]{0,80}$")
PAGE = 50
MAX_BYTES = 2_000_000


@webhook_router.post("/sales")
async def sales_webhook(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    secret = settings.sales_webhook_secret.strip()
    if not secret:
        raise HTTPException(status_code=503, detail="Sales webhooks are not set up (SALES_WEBHOOK_SECRET)")
    raw = await request.body()
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="too large")
    if not signature_ok(
        secret,
        request.headers.get("x-sales-timestamp"),
        request.headers.get("x-sales-signature"),
        raw,
        time.time(),
    ):
        raise HTTPException(status_code=401, detail="bad signature")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="body is not JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    event = str(request.headers.get("x-sales-event") or body.get("event") or "").strip()[:40]
    delivery = str(request.headers.get("x-sales-delivery") or body.get("delivery_id") or "").strip()[:80]
    if not event or not delivery:
        raise HTTPException(status_code=400, detail="event and delivery id are required")
    if session.get(SalesWebhookDelivery, delivery) is not None:
        return {"ok": True, "duplicate": True}
    session.add(SalesWebhookDelivery(delivery_id=delivery, event=event))
    result = handle_event(session, event, body)
    try:
        session.commit()
    except IntegrityError:  # the same delivery arriving twice at the same moment
        session.rollback()
        return {"ok": True, "duplicate": True}
    return {"ok": True, "event": event, **result}


MANILA = ZoneInfo("Asia/Manila")


def _iso(d: datetime | None) -> str:
    """Times in Manila, as the page shows them."""
    return d.astimezone(MANILA).isoformat() if d else ""


def _order_out(row: SalesOrder, settings: Settings, decisions: list[SalesDecision]) -> dict[str, Any]:
    out = map_order(row.order or {})
    out["status"] = row.status or out["status"]
    out["held"] = row.status == settings.sales_held_status
    out["received_at"] = _iso(row.last_event_at)
    out["not_in_snapshot_at"] = _iso(row.not_in_snapshot_at)
    out["decisions"] = [_decision_out(d) for d in decisions]
    pending = next((d for d in decisions if d.state in ("sending", "sent")), None)
    out["pending_decision"] = _decision_out(pending) if pending else None
    return out


def _decision_out(d: SalesDecision) -> dict[str, Any]:
    return {
        "decision_id": d.decision_id,
        "action": d.action,
        "reason": d.reason,
        "decided_by": d.decided_by,
        "decided_at": _iso(d.decided_at),
        "state": d.state,
        "attempts": d.attempts,
        "last_error": d.last_error,
        "result_message": d.result_message,
        "applied_at": _iso(d.applied_at),
    }


@router.get("/status")
def status(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Which directions are set up, and when the Sales Platform last sent anything."""
    last = session.scalar(select(func.max(SalesWebhookDelivery.received_at)))
    return {
        "configured": bool(settings.sales_webhook_secret.strip()),
        "decisions_ready": bool(
            settings.sales_decision_url.strip() and settings.sales_decision_secret.strip()
        ),
        "last_webhook_at": _iso(last),
        "held_status": settings.sales_held_status,
    }


@router.get("/orders")
def orders(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=500),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Orders the Sales Platform has sent us. status=held means its ON HOLD (AR) value."""
    stmt = select(SalesOrder)
    if status:
        if not re.match(r"^[a-z_]{1,30}$", status):
            raise HTTPException(status_code=400, detail="status is not valid")
        stmt = stmt.where(SalesOrder.status == (settings.sales_held_status if status == "held" else status))
    if q:
        if not SAFE.match(q):
            raise HTTPException(status_code=400, detail="q is not valid")
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(SalesOrder.customer_name.ilike(like), SalesOrder.so_ref.ilike(like)))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(SalesOrder.last_event_at.desc().nulls_last()).offset((page - 1) * PAGE).limit(PAGE)
    ).all()
    by_order: dict[str, list[SalesDecision]] = {}
    if rows:
        for d in session.scalars(
            select(SalesDecision)
            .where(SalesDecision.order_id.in_([r.id for r in rows]))
            .order_by(SalesDecision.decided_at.desc())
        ).all():
            by_order.setdefault(d.order_id, []).append(d)
    items = []
    for r in rows:
        o = _order_out(r, settings, by_order.get(r.id, []))
        o.pop("lines", None)
        items.append(o)
    return {
        "configured": bool(settings.sales_webhook_secret.strip()),
        "items": items,
        "page": page,
        "total": total,
    }


@router.get("/orders/{order_id}")
def order(
    order_id: str, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    if not ORDER_ID.match(order_id):
        raise HTTPException(status_code=400, detail="order id is not valid")
    row = session.get(SalesOrder, order_id)
    if row is None:
        raise HTTPException(
            status_code=404, detail="This order has not been received from the Sales Platform"
        )
    decisions = session.scalars(
        select(SalesDecision)
        .where(SalesDecision.order_id == order_id)
        .order_by(SalesDecision.decided_at.desc())
    ).all()
    return {"order": _order_out(row, settings, list(decisions))}


class DecisionBody(BaseModel):
    action: str = Field(max_length=20)
    reason: str = Field(default="", max_length=300)


@router.post("/orders/{order_id}/decision")
def decide(
    order_id: str,
    body: DecisionBody,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    who: str = Depends(acting_user),
) -> dict[str, Any]:
    """Save the AR team's decision and send it to the Sales Platform at once; a failed delivery is retried by the
    sales_decisions job. The order stays as it is here until the Sales Platform confirms."""
    if not ORDER_ID.match(order_id):
        raise HTTPException(status_code=400, detail="order id is not valid")
    if body.action not in ACTIONS:
        raise HTTPException(status_code=400, detail=f"action must be one of {', '.join(ACTIONS)}")
    problem = reason_problem(body.action, body.reason)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if not (settings.sales_decision_url.strip() and settings.sales_decision_secret.strip()):
        raise HTTPException(
            status_code=503,
            detail="Decisions cannot be sent yet: the Sales Platform's address (SALES_DECISION_URL) is not set",
        )
    row = session.get(SalesOrder, order_id)
    if row is None:
        raise HTTPException(
            status_code=404, detail="This order has not been received from the Sales Platform"
        )
    if row.status != settings.sales_held_status:
        raise HTTPException(status_code=409, detail="This order is no longer on hold")
    if open_decision(session, order_id) is not None:
        raise HTTPException(
            status_code=409, detail="A decision on this order is already waiting for the Sales Platform"
        )
    d = new_decision(session, row, body.action, body.reason, who)
    session.add(
        AuditLog(
            actor=who,
            action=f"sales_order.{body.action}",
            subject_type="sales_order",
            subject_id=order_id,
            detail={"so_ref": row.so_ref, "customer": row.customer_name, "reason": d.reason,
                    "decision_id": d.decision_id},
            request_id=getattr(request.state, "request_id", None),
        )
    )  # fmt: skip
    session.commit()  # saved before sending: a crash mid-send leaves it for the retry job, never lost
    deliver(session, settings, d)
    session.commit()
    return {"decision": _decision_out(d)}
