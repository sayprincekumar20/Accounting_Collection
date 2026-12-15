"""Sales Orders (phase 1, read-only): the mapper and the /v1/sales endpoints against a fake Sales API."""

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


def test_mapper_reads_both_spellings_and_leaves_margins_out():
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
    assert "margin_pct" not in detail["lines"][0] and "cost_basis" not in detail["lines"][0]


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
        assert req.method == "GET"  # phase 1 never changes anything in the Sales Platform
        for prefix, resp in responses:
            if req.url.path.endswith(prefix):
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
