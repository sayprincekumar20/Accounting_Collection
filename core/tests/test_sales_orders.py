"""Sales Orders on AR hold: the mapper, the read endpoints and the two AR actions against a fake Sales API."""

import httpx
import pytest

from app.api import sales_orders as api
from app.config import get_settings
from app.domain.sales_orders import map_order, unwrap_list, unwrap_one
from app.sales_client import SalesClient, SalesError

LIST_ROW = {
    "ROWID": "9001",
    "so_ref": "SO-B101122600001",
    "zoho_salesorder_number": "SO26-18756",
    "status": "held",
    "customer_id": "4600000123",
    "customer_name": "ZOHO FORM TEST ACCOUNT",
    "channel": "Food Service",
    "branch_name": "Rare Global Food Trading Corp.",
    "warehouse_name": "Glacier South RGF",
    "order_date": "2026-12-14",
    "delivery_date": "2026-12-16",
    "sub_total": "1000",
    "tax_total": 120,
    "shipping_charge": None,
    "total": "1120.00",
    "zoho_invoice_status": "not_invoiced",
    "hold_reason": "Overdue balance",
    "modifiedtime": "2026-12-14 10:00:00",
}
DETAIL = {
    "id": "9001",
    "soRef": "SO-B101122600001",
    "status": "held",
    "customerName": "ZOHO FORM TEST ACCOUNT",
    "subTotal": 1000,
    "totalTaxAmount": 120,
    "total": 1120,
    "isInclusiveTax": False,
    "paymentTermsLabel": "Net 30",
    "holdTrigger": "credit_check",
    "arSnapshot": {"overdue": 5000, "limit": 20000},
    "allowedOrderActions": ["release", "recheck-balance"],
    "lines": [
        {"item_name": "Beef Brisket", "quantity": 35, "rate": 28.57, "cost_basis": 20, "margin_pct": 30}
    ],
}


def test_mapper_reads_both_spellings():
    row = map_order(LIST_ROW)
    assert row["id"] == "9001" and row["so_number"] == "SO-B101122600001"
    assert row["zoho_so_number"] == "SO26-18756"
    assert row["sub_total"] == 1000.0 and row["tax_total"] == 120.0 and row["shipping"] == 0.0
    assert row["total"] == 1120.0
    assert row["updated_at"] == "2026-12-14 10:00:00"
    assert row["hold"]["reason"] == "Overdue balance"
    detail = map_order(DETAIL)
    assert detail["so_number"] == "SO-B101122600001" and detail["payment_terms"] == "Net 30"
    assert detail["tax_total"] == 120.0
    assert detail["hold"]["trigger"] == "credit_check"
    assert detail["hold"]["ar_snapshot"] == {"overdue": 5000, "limit": 20000}
    assert detail["allowed_actions"] == ["release", "recheck-balance"]
    assert detail["lines"][0]["item_name"] == "Beef Brisket"
    assert detail["lines"][0]["est_cost"] == 20.0 and detail["lines"][0]["margin_pct"] == 30.0
    assert row["allowed_actions"] is None  # a list row does not say what is allowed
    assert detail["customer_ar"]["overdue_balance"] == 5000.0
    assert detail["hold"]["threshold"] == 20000.0


def test_unwrap_accepts_list_and_common_envelopes():
    assert unwrap_list([LIST_ROW]) == ([LIST_ROW], None)
    assert unwrap_list({"orders": [LIST_ROW], "total": "41"}) == ([LIST_ROW], 41)
    assert unwrap_list({"data": [LIST_ROW, "junk"]}) == ([LIST_ROW], None)
    assert unwrap_list("nope") == ([], None)
    assert unwrap_one({"order": DETAIL}) == DETAIL
    assert unwrap_one(DETAIL) == DETAIL


def _transport(calls, responses):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        for prefix, resp in responses:
            method, _, path = prefix.rpartition(" ")
            if (method or "GET") == req.method and req.url.path.endswith(path):
                return resp() if callable(resp) else resp
        return httpx.Response(404, json={"message": "no route"})

    return httpx.MockTransport(handler)


@pytest.fixture()
def sales(client, monkeypatch):
    monkeypatch.setenv("SALES_API_URL", "https://sales.example/server/sales_order_api/")
    monkeypatch.setenv("SALES_API_KEY", "sales-key")
    get_settings.cache_clear()
    calls: list[httpx.Request] = []
    responses: list = []
    monkeypatch.setattr(
        api,
        "sales_factory",
        lambda s: SalesClient(s, httpx.Client(transport=_transport(calls, responses))),
    )
    yield calls, responses
    get_settings.cache_clear()


def test_not_connected_without_settings(client, monkeypatch):
    monkeypatch.setenv("SALES_API_URL", "")
    monkeypatch.setenv("SALES_API_KEY", "")
    get_settings.cache_clear()
    assert client.get("/v1/sales/status").json() == {"configured": False}
    assert client.get("/v1/sales/orders").status_code == 503
    get_settings.cache_clear()


def test_needs_the_service_key(client):
    from fastapi.testclient import TestClient

    from app.main import create_app

    assert TestClient(create_app()).get("/v1/sales/orders").status_code == 401


def test_orders_list_passes_filters_key_and_acting_name(client, sales):
    calls, responses = sales
    responses.append(("/orders", httpx.Response(200, json={"orders": [LIST_ROW], "total": 1})))
    res = client.get(
        "/v1/sales/orders",
        params={"status": "held", "q": "TEST", "page": 2, "sort": "bogus", "delivery_from": "2026-12-01"},
        headers={"X-Acting-User": "Maria%20Santos"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1 and body["page"] == 2
    assert body["items"][0]["so_number"] == "SO-B101122600001"
    assert "lines" not in body["items"][0]
    req = calls[0]
    assert str(req.url).startswith("https://sales.example/server/sales_order_api/orders?")
    assert req.url.params["status"] == "held" and req.url.params["page"] == "2"
    assert "sort" not in req.url.params  # unknown sort keys are not passed on
    assert req.headers["X-API-Key"] == "sales-key"
    assert req.headers["X-Acting-User"] == "Maria%20Santos"


def test_bad_filters_are_refused_before_calling_sales(client, sales):
    calls, _ = sales
    assert client.get("/v1/sales/orders", params={"delivery_from": "15/12/2026"}).status_code == 400
    assert client.get("/v1/sales/orders", params={"status": "HELD;drop"}).status_code == 400
    assert client.get("/v1/sales/orders/..%2Fsettings").status_code in (400, 404)
    assert client.get("/v1/sales/customers", params={"q": "ab"}).status_code == 422
    assert calls == []


def test_held_keeps_only_held_orders(client, sales):
    calls, responses = sales
    other = {**LIST_ROW, "ROWID": "9002", "status": "confirmed"}
    responses.append(("/orders", httpx.Response(200, json=[LIST_ROW, other])))
    body = client.get("/v1/sales/held").json()
    assert [o["id"] for o in body["items"]] == ["9001"]
    assert calls[0].url.params["status"] == "held"


def test_order_detail_and_not_found(client, sales):
    _, responses = sales
    responses.append(("/orders/9001", httpx.Response(200, json={"order": DETAIL})))
    body = client.get("/v1/sales/orders/9001").json()
    assert body["order"]["allowed_actions"] == ["release", "recheck-balance"]
    assert client.get("/v1/sales/orders/404404").status_code == 404


def test_refused_key_and_outage_are_502_and_reads_retry_once(client, sales):
    calls, responses = sales
    responses.append(("/me", httpx.Response(401, json={"message": "Unauthorized"})))
    assert client.get("/v1/sales/me").status_code == 502
    responses.clear()
    responses.append(("/orders", httpx.Response(503)))
    calls.clear()
    res = client.get("/v1/sales/orders")
    assert res.status_code == 502
    assert len(calls) == 2  # one retry, then give up


def test_customer_search(client, sales):
    _, responses = sales
    responses.append(
        (
            "/customers",
            httpx.Response(200, json={"customers": [{"id": "1", "name": "ACME", "payment_terms": "Net 30"}]}),
        )
    )
    assert client.get("/v1/sales/customers", params={"q": "acm"}).json() == {
        "items": [{"id": "1", "name": "ACME", "payment_terms": "Net 30"}]
    }


def test_client_raises_sales_error_on_network_failure():
    from app.config import Settings

    def boom(_req):
        raise httpx.ConnectError("down")

    c = SalesClient(
        Settings(sales_api_url="https://x", sales_api_key="k"),
        httpx.Client(transport=httpx.MockTransport(boom)),
    )
    with pytest.raises(SalesError) as err:
        c.get("/orders")
    assert err.value.status == 502


def _released(**kw):
    return {**DETAIL, "status": "confirmed", "allowedOrderActions": ["void"], **kw}


def test_release_sends_reason_and_name_then_reads_the_order_again(client, sales, db):
    from sqlalchemy import select

    from app.models import AuditLog

    calls, responses = sales
    state = {"released": False}

    def detail():
        return httpx.Response(200, json=_released() if state["released"] else DETAIL)

    def do_release():
        state["released"] = True
        return httpx.Response(200, json={"ok": True})

    responses += [("GET /orders/9001", detail), ("POST /orders/9001/release", do_release)]
    res = client.post(
        "/v1/sales/orders/9001/release",
        json={"reason": "Customer paid 483,066.55 on Dec 14"},
        headers={"X-Acting-User": "Maria%20Santos", "Idempotency-Key": "abc123"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["order"]["status"] == "confirmed" and res.json()["status_before"] == "held"
    post = [c for c in calls if c.method == "POST"]
    assert len(post) == 1
    assert post[0].headers["X-Acting-User"] == "Maria%20Santos"
    assert post[0].headers["Idempotency-Key"] == "abc123"
    assert post[0].headers["X-API-Key"] == "sales-key"
    assert post[0].read() == b'{"reason":"Customer paid 483,066.55 on Dec 14"}'
    line = db.scalars(select(AuditLog).where(AuditLog.action == "sales_order.release")).one()
    assert line.actor == "Maria Santos" and line.subject_id == "9001"
    assert line.detail["status_before"] == "held" and line.detail["status_after"] == "confirmed"


def test_release_needs_a_name_and_a_reason(client, sales):
    calls, _ = sales
    assert client.post("/v1/sales/orders/9001/release", json={"reason": "paid"}).status_code == 400
    res = client.post("/v1/sales/orders/9001/release", json={"reason": "x"}, headers={"X-Acting-User": "M"})
    assert res.status_code == 422
    assert calls == []


def test_action_not_allowed_by_the_sales_platform_is_refused_without_posting(client, sales):
    calls, responses = sales
    responses.append(("GET /orders/9001", httpx.Response(200, json=_released())))
    res = client.post("/v1/sales/orders/9001/recheck-balance", headers={"X-Acting-User": "M"})
    assert res.status_code == 409
    assert "does not allow" in res.json()["detail"]
    assert all(c.method == "GET" for c in calls)


def test_recheck_balance_posts_and_returns_the_fresh_order(client, sales):
    calls, responses = sales
    responses += [
        ("GET /orders/9001", httpx.Response(200, json={**DETAIL, "recheckStatus": "still_overdue"})),
        ("POST /orders/9001/recheck-balance", httpx.Response(200, json={})),
    ]
    res = client.post("/v1/sales/orders/9001/recheck-balance", headers={"X-Acting-User": "M"})
    assert res.status_code == 200
    assert res.json()["order"]["hold"]["recheck_status"] == "still_overdue"
    assert [c.method for c in calls] == ["GET", "POST", "GET"]


def test_sales_refusal_is_passed_on_as_409(client, sales):
    _, responses = sales
    responses += [
        ("GET /orders/9001", httpx.Response(200, json=DETAIL)),
        ("POST /orders/9001/release", httpx.Response(400, json={"message": "Reason is required"})),
    ]
    res = client.post(
        "/v1/sales/orders/9001/release", json={"reason": "paid in full"}, headers={"X-Acting-User": "M"}
    )
    assert res.status_code == 409
    assert res.json()["detail"] == "Sales Platform: Reason is required"


def test_post_is_never_retried():
    from app.config import Settings

    n = {"calls": 0}

    def fail(_req):
        n["calls"] += 1
        return httpx.Response(503)

    c = SalesClient(
        Settings(sales_api_url="https://x", sales_api_key="k"),
        httpx.Client(transport=httpx.MockTransport(fail)),
    )
    with pytest.raises(SalesError):
        c.post("/orders/1/release", {"reason": "r"}, "M", "k1")
    assert n["calls"] == 1
