"""Sales Platform <-> Finance Hub by webhooks (Prince, 15 and 21 Dec 2026).

In:  the Sales Platform sends order.held, order.updated, order.status_changed, order.decision_applied and a nightly
     orders.held_snapshot to /v1/webhooks/sales. Each order event carries the whole order; we keep the latest one.
Out: an AR decision (release, keep on hold, re-check balance) is saved first, then sent as a signed `ar.decision` to
     SALES_DECISION_URL. A delivery that fails is retried (1, 5, 30 minutes, then hourly) for 24 hours by the
     sales_decisions job. The Sales Platform answers later with order.decision_applied (applied or rejected).
No client is ever messaged from here: this only talks to the Sales Platform.
"""

import json
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.domain.sales_orders import (
    GIVE_UP_HOURS,
    OPEN_STATES,
    final_refusal,
    money,
    retry_after_minutes,
    signature,
    text,
)
from app.models import SalesDecision, SalesOrder

log = logging.getLogger("rgf.sales")
ORDER_EVENTS = ("order.held", "order.updated", "order.status_changed", "order.decision_applied")


def _when(v: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def upsert_order(session: Session, order: dict[str, Any], event: str, occurred_at: datetime | None) -> str:
    """Keep the newest description of an order. An older event arriving late changes nothing. Returns what happened."""
    oid = text(order.get("id"))
    if not oid or len(oid) > 64:
        return "no order id"
    row = session.get(SalesOrder, oid)
    if row and row.last_event_at and occurred_at and occurred_at < row.last_event_at:
        return "older than what we have"
    if row is None:
        row = SalesOrder(id=oid)
        session.add(row)
    row.so_ref = text(order.get("so_ref"))[:40]
    row.status = text(order.get("status")).lower()[:30]
    row.customer_id = text(order.get("customer_id"))[:40]
    row.customer_name = text(order.get("customer_name"))
    row.total = money(order.get("total"))
    row.order = order
    row.last_event = event[:40]
    row.last_event_at = occurred_at or datetime.now(UTC)
    row.not_in_snapshot_at = None
    row.updated_at = datetime.now(UTC)
    return "saved"


def handle_event(session: Session, event: str, body: dict[str, Any]) -> dict[str, Any]:
    """Apply one verified, new delivery. The caller commits."""
    occurred = _when(body.get("occurred_at"))
    if event in ORDER_EVENTS:
        order = body.get("order")
        if not isinstance(order, dict):
            return {"ignored": "no order"}
        out: dict[str, Any] = {"order": upsert_order(session, order, event, occurred)}
        if event == "order.decision_applied":
            out["decision"] = apply_result(session, body.get("decision"), occurred)
        return out
    if event == "orders.held_snapshot":
        return apply_snapshot(session, body, occurred)
    return {"ignored": f"unknown event {event[:40]}"}


def apply_result(session: Session, decision: Any, occurred: datetime | None) -> str:
    if not isinstance(decision, dict):
        return "no decision block"
    row = session.get(SalesDecision, text(decision.get("decision_id"))[:36])
    if row is None:
        return "unknown decision"
    result = text(decision.get("result")).lower()
    row.state = "applied" if result == "applied" else "rejected"
    row.result_message = text(decision.get("message"))[:500]
    row.applied_at = _when(decision.get("applied_at")) or occurred or datetime.now(UTC)
    row.next_try_at = None
    return row.state


def apply_snapshot(session: Session, body: dict[str, Any], occurred: datetime | None) -> dict[str, Any]:
    """The nightly list of every order still ON HOLD (AR). A held order of ours that is missing from it was released or
    changed while a webhook went astray: it leaves the On hold list. Orders in the list we have never received are
    counted so the Sales team can resend them."""
    settings = get_settings()
    items = body.get("orders") if isinstance(body.get("orders"), list) else body.get("order_ids")
    if not isinstance(items, list):
        return {"ignored": "no orders list"}
    ids = {text(x.get("id")) if isinstance(x, dict) else text(x) for x in items} - {""}
    held = session.scalars(select(SalesOrder).where(SalesOrder.status == settings.sales_held_status)).all()
    gone = 0
    for row in held:
        if row.id not in ids:
            row.status = "not_on_hold"
            row.not_in_snapshot_at = occurred or datetime.now(UTC)
            row.updated_at = datetime.now(UTC)
            gone += 1
    known = set(session.scalars(select(SalesOrder.id).where(SalesOrder.id.in_(ids))).all()) if ids else set()
    return {"held": len(ids), "left_hold_list": gone, "never_received": len(ids - known)}


# --- decisions ---------------------------------------------------------------------------------------------------


def open_decision(session: Session, order_id: str) -> SalesDecision | None:
    return session.scalars(
        select(SalesDecision)
        .where(SalesDecision.order_id == order_id, SalesDecision.state.in_(OPEN_STATES))
        .order_by(SalesDecision.decided_at.desc())
    ).first()


def new_decision(session: Session, order: SalesOrder, action: str, reason: str, who: str) -> SalesDecision:
    now = datetime.now(UTC)
    row = SalesDecision(
        decision_id=str(uuid.uuid4()),
        order_id=order.id,
        so_ref=order.so_ref,
        action=action,
        reason=reason.strip(),
        decided_by=who,
        decided_at=now,
        state="sending",
        attempts=0,
        next_try_at=now,
    )
    session.add(row)
    return row


def decision_body(d: SalesDecision) -> bytes:
    return json.dumps(
        {
            "decision_id": d.decision_id,
            "order_id": d.order_id,
            "so_ref": d.so_ref,
            "action": d.action,
            "reason": d.reason,
            "decided_by": d.decided_by,
            "decided_at": d.decided_at.astimezone(UTC).isoformat(),
        },
        separators=(",", ":"),
    ).encode()


def deliver(session: Session, settings: Settings, d: SalesDecision, http: httpx.Client | None = None) -> str:
    """One delivery try of a decision. Updates the row (the caller commits) and returns its new state."""
    now = datetime.now(UTC)
    d.attempts += 1
    if not (settings.sales_decision_url.strip() and settings.sales_decision_secret.strip()):
        d.last_error = "SALES_DECISION_URL or SALES_DECISION_SECRET is not set"
        return _after_failure(d, now)
    body = decision_body(d)
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Finance-Event": "ar.decision",
        "X-Finance-Delivery": d.decision_id,
        "X-Finance-Timestamp": ts,
        "X-Finance-Signature": signature(settings.sales_decision_secret.strip(), ts, body),
    }
    client = http or httpx.Client(timeout=10)
    try:
        res = client.post(settings.sales_decision_url.strip(), content=body, headers=headers)
    except httpx.HTTPError as exc:
        d.last_error = f"not reachable: {type(exc).__name__}"
        return _after_failure(d, now)
    finally:
        if http is None:
            client.close()
    if 200 <= res.status_code < 300:
        d.state, d.sent_at, d.next_try_at, d.last_error = "sent", now, None, ""
        return d.state
    d.last_error = f"HTTP {res.status_code}: {res.text[:200]}"
    if final_refusal(res.status_code):
        d.state, d.next_try_at = "failed", None
        return d.state
    return _after_failure(d, now)


def _after_failure(d: SalesDecision, now: datetime) -> str:
    if now - d.decided_at >= timedelta(hours=GIVE_UP_HOURS):
        d.state, d.next_try_at = "failed", None
    else:
        d.state, d.next_try_at = "sending", now + timedelta(minutes=retry_after_minutes(d.attempts))
    return d.state


def sales_decisions_job(session: Session, http: httpx.Client | None = None) -> dict[str, Any]:
    """Every 5 minutes: try again every decision whose delivery failed and whose next try is due."""
    settings = get_settings()
    now = datetime.now(UTC)
    due = session.scalars(
        select(SalesDecision)
        .where(SalesDecision.state == "sending", SalesDecision.next_try_at <= now)
        .order_by(SalesDecision.decided_at)
        .limit(50)
    ).all()
    out = {"tried": 0, "sent": 0, "failed": 0}
    for d in due:
        out["tried"] += 1
        state = deliver(session, settings, d, http)
        if state in ("sent", "failed"):
            out[state] += 1
        session.commit()
    return out
