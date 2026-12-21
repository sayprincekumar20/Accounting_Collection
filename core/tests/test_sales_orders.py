"""Sales orders by webhooks both ways: signed events in, AR decisions out, retries, and the page's reads."""

import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.domain.sales_orders import map_order, reason_problem, retry_after_minutes, signature, signature_ok
from app.engine import sales as engine
from app.models import AuditLog, SalesDecision, SalesOrder

IN_SECRET = "a" * 64
OUT_SECRET = "b" * 64
DECISION_URL = "https://sales.example/api/webhooks/finance-hub"

ORDER = {
    "id": "40318000000535943",
    "so_ref": "SO-B104122600002",
    "zoho_salesorder_number": "SO26-18756",
    "status": "held",
    "customer_id": "4600000123",
    "customer_name": "ZOHO FORM TEST ACCOUNT",
    "channel": "Key Accounts - Food",
    "branch": "Rare Global Food Trading Corp.",
    "warehouse": "Mets Cold Storage Services Inc. RGF",
    "salesperson": "Vanessa Lhee Cortejos",
    "created_by_name": "Kristian Bagatsing",
    "created_at": "2026-12-09T16:37:00+08:00",
    "order_date": "2026-12-09",
    "delivery_date": "2026-12-10",
    "sub_total": 10000,
    "tax_total": 0,
    "shipping_charge": 0,
    "total": "10000.00",
    "payment_terms_label": "Net 30",
    "hold": {
        "reason": "Held automatically: overdue balance",
        "held_at": "2026-12-09T16:37:00+08:00",
        "held_by_name": "Kristian Bagatsing",
        "trigger": "auto_on_confirm",
        "limit": 10000,
        "overdue_at_hold": 483066.55,
    },
    "ar": {"overdue_balance": 483066.55, "total_receivable": None, "as_of": "2026-12-09T16:37:00+08:00"},
    "lines": [
        {
            "line_id": "L1",
            "sku": "TESTCOMPO",
            "item_name": "COMPO WITH STOCK 1",
            "category": "Beef",
            "quantity": 100,
            "uom": "kg",
            "order_in_box": True,
            "boxes": 4,
            "kg_per_box": 25,
            "rate": 100,
            "tax_name": "VAT",
            "tax_percentage": 12,
            "line_total": 10000,
            "cost_basis": 10.2,
            "margin_pct": 89.8,
            "zoho_qty_invoiced": 0,
        }
    ],
}


@pytest.fixture()
def sales(client, monkeypatch):
    monkeypatch.setenv("SALES_WEBHOOK_SECRET", IN_SECRET)
    monkeypatch.setenv("SALES_DECISION_SECRET", OUT_SECRET)
    monkeypatch.setenv("SALES_DECISION_URL", DECISION_URL)
    get_settings.cache_clear()
    sent: list[httpx.Request] = []
    answers: list = [httpx.Response(202, json={"ok": True})]

    def handler(req: httpx.Request) -> httpx.Response:
        sent.append(req)
        a = answers[0] if len(answers) == 1 else answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    real = engine.deliver
    monkeypatch.setattr(
        "app.api.sales_orders.deliver",
        lambda session, settings, d, http=None: real(
            session, settings, d, httpx.Client(transport=httpx.MockTransport(handler))
        ),
    )
    client.sent, client.answers, client.handler = sent, answers, handler
    yield client
    get_settings.cache_clear()


def post_event(client, event, body, *, delivery=None, secret=IN_SECRET, ts=None):
    payload = json.dumps({"event": event, **body}).encode()
    stamp = str(ts if ts is not None else int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Sales-Event": event,
        "X-Sales-Delivery": delivery or f"dlv-{event}-{time.time_ns()}",
        "X-Sales-Timestamp": stamp,
        "X-Sales-Signature": signature(secret, stamp, payload),
    }
    no_key = {k: v for k, v in client.headers.items() if k.lower() != "x-api-key"}
    return client.post("/v1/webhooks/sales", content=payload, headers={**no_key, **headers})


def held(client, **order):
    return post_event(
        client, "order.held", {"occurred_at": "2026-12-09T16:37:05+08:00", "order": {**ORDER, **order}}
    )


def decide(client, order_id=ORDER["id"], who="M", **body):
    return client.post(f"/v1/sales/orders/{order_id}/decision", json=body, headers={"X-Acting-User": who})


def job(db, client):
    return engine.sales_decisions_job(db, httpx.Client(transport=httpx.MockTransport(client.handler)))


# --- pure rules ---------------------------------------------------------------------------------------------------


def test_mapper_reads_the_agreed_webhook_shape():
    o = map_order(ORDER)
    assert o["so_number"] == "SO-B104122600002" and o["zoho_so_number"] == "SO26-18756"
    assert o["total"] == 10000.0 and o["payment_terms"] == "Net 30"
    assert o["hold"]["held_by"] == "Kristian Bagatsing" and o["hold"]["threshold"] == 10000.0
    assert o["customer_ar"]["overdue_balance"] == 483066.55 and o["customer_ar"]["total_receivable"] is None
    line = o["lines"][0]
    assert (line["sku"], line["category"], line["boxes"], line["kg_per_box"]) == (
        "TESTCOMPO",
        "Beef",
        4.0,
        25.0,
    )
    assert (line["est_cost"], line["margin_pct"], line["tax_percentage"]) == (10.2, 89.8, 12.0)


def test_signature_needs_the_secret_a_fresh_timestamp_and_the_exact_body():
    now = time.time()
    ts = str(int(now))
    sig = signature(IN_SECRET, ts, b"{}")
    assert signature_ok(IN_SECRET, ts, sig, b"{}", now)
    assert not signature_ok(IN_SECRET, ts, sig, b"{ }", now)  # body changed
    assert not signature_ok("other", ts, sig, b"{}", now)  # wrong secret
    assert not signature_ok(IN_SECRET, ts, sig, b"{}", now + 301)  # too old
    assert not signature_ok("", ts, sig, b"{}", now)  # no secret set
    assert not signature_ok(IN_SECRET, None, sig, b"{}", now)


def test_reasons_and_retry_gaps():
    assert reason_problem("release", "ok") == "a reason (3 to 300 characters) is required"
    assert reason_problem("keep_on_hold", "Waiting for payment") is None
    assert reason_problem("recheck_balance", "") is None
    assert reason_problem("void", "x") == "unknown action"
    assert [retry_after_minutes(n) for n in (1, 2, 3, 4, 9)] == [1, 5, 30, 60, 60]


# --- incoming webhooks --------------------------------------------------------------------------------------------


def test_held_order_is_saved_and_listed(sales, db):
    res = held(sales)
    assert res.status_code == 200, res.text
    assert res.json()["order"] == "saved"
    body = sales.get("/v1/sales/orders", params={"status": "held"}).json()
    assert body["total"] == 1 and body["items"][0]["so_number"] == "SO-B104122600002"
    assert body["items"][0]["held"] is True and "lines" not in body["items"][0]
    detail = sales.get(f"/v1/sales/orders/{ORDER['id']}").json()["order"]
    assert detail["lines"][0]["item_name"] == "COMPO WITH STOCK 1"
    assert sales.get("/v1/sales/orders", params={"q": "zoho form"}).json()["total"] == 1


def test_unsigned_wrong_or_old_webhooks_change_nothing(sales, db):
    payload = json.dumps({"event": "order.held", "order": ORDER}).encode()
    no_key = {k: v for k, v in sales.headers.items() if k.lower() != "x-api-key"}
    assert sales.post("/v1/webhooks/sales", content=payload, headers=no_key).status_code == 401
    assert post_event(sales, "order.held", {"order": ORDER}, secret="wrong").status_code == 401
    assert post_event(sales, "order.held", {"order": ORDER}, ts=int(time.time()) - 600).status_code == 401
    assert db.scalars(select(SalesOrder)).all() == []


def test_without_the_secret_the_receiver_is_off(client, monkeypatch):
    monkeypatch.setenv("SALES_WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    assert post_event(client, "order.held", {"order": ORDER}).status_code == 503
    get_settings.cache_clear()


def test_a_repeated_delivery_and_an_older_event_change_nothing(sales, db):
    body = {"occurred_at": "2026-12-09T16:37:05+08:00", "order": ORDER}
    first = post_event(sales, "order.held", body, delivery="d1")
    again = post_event(sales, "order.held", body, delivery="d1")
    assert first.json()["order"] == "saved" and again.json() == {"ok": True, "duplicate": True}
    late = post_event(
        sales, "order.updated", {"occurred_at": "2026-12-09T10:00:00+08:00", "order": {**ORDER, "total": 1}}
    )
    assert late.json()["order"] == "older than what we have"
    assert float(db.get(SalesOrder, ORDER["id"]).total) == 10000.0


def test_status_change_from_the_sales_platform_takes_the_order_off_the_hold_list(sales, db):
    held(sales)
    post_event(
        sales,
        "order.status_changed",
        {
            "occurred_at": "2026-12-10T09:00:00+08:00",
            "order": {**ORDER, "status": "void", "previous_status": "held"},
        },
    )
    assert sales.get("/v1/sales/orders", params={"status": "held"}).json()["total"] == 0
    assert sales.get(f"/v1/sales/orders/{ORDER['id']}").json()["order"]["status"] == "void"


def test_nightly_snapshot_closes_orders_no_longer_held(sales, db):
    held(sales)
    held(sales, id="2", so_ref="SO-2")
    res = post_event(
        sales,
        "orders.held_snapshot",
        {"occurred_at": "2026-12-11T02:00:00+08:00", "orders": [{"id": "2"}, {"id": "3"}]},
    )
    assert res.json() == {
        "ok": True,
        "event": "orders.held_snapshot",
        "held": 2,
        "left_hold_list": 1,
        "never_received": 1,
    }
    assert db.get(SalesOrder, ORDER["id"]).status == "not_on_hold"
    assert db.get(SalesOrder, "2").status == "held"


# --- AR decisions -------------------------------------------------------------------------------------------------


def test_release_is_saved_signed_and_sent_then_confirmed(sales, db):
    held(sales)
    res = decide(sales, who="Maria%20Santos", action="release", reason="Customer paid on Dec 14")
    assert res.status_code == 200, res.text
    d = res.json()["decision"]
    assert d["state"] == "sent" and d["decided_by"] == "Maria Santos"
    req = sales.sent[0]
    assert str(req.url) == DECISION_URL and req.method == "POST"
    raw = req.read()
    ts, sig = req.headers["X-Finance-Timestamp"], req.headers["X-Finance-Signature"]
    assert signature_ok(OUT_SECRET, ts, sig, raw, time.time())
    assert (
        req.headers["X-Finance-Event"] == "ar.decision"
        and req.headers["X-Finance-Delivery"] == d["decision_id"]
    )
    sent = json.loads(raw)
    assert (sent["action"], sent["reason"], sent["decided_by"]) == (
        "release",
        "Customer paid on Dec 14",
        "Maria Santos",
    )
    assert (sent["order_id"], sent["so_ref"]) == (ORDER["id"], ORDER["so_ref"])
    assert db.scalar(select(AuditLog).where(AuditLog.action == "sales_order.release")).actor == "Maria Santos"
    # a second decision waits until the Sales Platform answers
    assert decide(sales, action="recheck_balance").status_code == 409
    # the Sales Platform confirms
    post_event(
        sales,
        "order.decision_applied",
        {
            "occurred_at": "2026-12-15T15:20:00+08:00",
            "order": {**ORDER, "status": "confirmed", "previous_status": "held"},
            "decision": {"decision_id": d["decision_id"], "action": "release", "result": "applied"},
        },
    )
    o = sales.get(f"/v1/sales/orders/{ORDER['id']}").json()["order"]
    assert o["status"] == "confirmed" and o["held"] is False and o["pending_decision"] is None
    assert o["decisions"][0]["state"] == "applied"


def test_a_refused_decision_is_shown_with_the_sales_platforms_message(sales, db):
    held(sales)
    d = decide(sales, action="keep_on_hold", reason="Waiting for payment on Dec 20").json()["decision"]
    post_event(
        sales,
        "order.decision_applied",
        {
            "order": {**ORDER, "status": "void"},
            "decision": {
                "decision_id": d["decision_id"],
                "result": "rejected",
                "message": "Order was voided",
            },
        },
    )
    row = db.get(SalesDecision, d["decision_id"])
    db.refresh(row)
    assert row.state == "rejected" and row.result_message == "Order was voided"


def test_decisions_are_checked_before_anything_is_sent(sales, db):
    held(sales)
    assert decide(sales, action="release", reason="x").status_code == 422
    assert decide(sales, action="void", reason="paid").status_code == 400
    no_name = sales.post(
        f"/v1/sales/orders/{ORDER['id']}/decision", json={"action": "release", "reason": "paid"}
    )
    assert no_name.status_code == 400
    assert decide(sales, order_id="999", action="recheck_balance").status_code == 404
    held(sales, id="5", status="confirmed")
    assert decide(sales, order_id="5", action="recheck_balance").status_code == 409
    assert sales.sent == []


def test_without_the_sales_address_no_decision_is_taken(sales, db, monkeypatch):
    held(sales)
    monkeypatch.setenv("SALES_DECISION_URL", "")
    get_settings.cache_clear()
    assert decide(sales, action="recheck_balance").status_code == 503
    assert db.scalars(select(SalesDecision)).all() == []


def test_a_failed_delivery_is_retried_by_the_job_then_sent(sales, db):
    held(sales)
    sales.answers[:] = [httpx.Response(404, text="Cannot POST"), httpx.Response(202)]
    d = decide(sales, action="recheck_balance").json()["decision"]
    assert d["state"] == "sending" and d["attempts"] == 1 and "404" in d["last_error"]
    row = db.get(SalesDecision, d["decision_id"])
    db.refresh(row)
    assert row.next_try_at > datetime.now(UTC)
    assert job(db, sales)["tried"] == 0  # not due yet
    row.next_try_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert job(db, sales) == {"tried": 1, "sent": 1, "failed": 0}
    db.refresh(row)
    assert row.state == "sent" and row.attempts == 2
    # the same decision id both times, so the Sales Platform applies it once
    assert {r.headers["X-Finance-Delivery"] for r in sales.sent} == {d["decision_id"]}


def test_a_final_refusal_is_not_retried_and_24_hours_is_the_limit(sales, db):
    held(sales)
    sales.answers[:] = [httpx.Response(422, json={"message": "Reason is required"})]
    assert decide(sales, action="release", reason="paid in full").json()["decision"]["state"] == "failed"
    held(sales, id="6")
    sales.answers[:] = [httpx.ConnectError("down")]
    d2 = decide(sales, order_id="6", action="recheck_balance").json()["decision"]
    row = db.get(SalesDecision, d2["decision_id"])
    db.refresh(row)
    row.decided_at = datetime.now(UTC) - timedelta(hours=25)
    row.next_try_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    job(db, sales)
    db.refresh(row)
    assert row.state == "failed" and "not reachable" in row.last_error


def test_status_says_what_is_set_up(sales, db):
    held(sales)
    s = sales.get("/v1/sales/status").json()
    assert s["configured"] is True and s["decisions_ready"] is True and s["last_webhook_at"]
