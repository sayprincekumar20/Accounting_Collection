import json

import pytest
from fastapi.testclient import TestClient

from app.domain.zoho_events import invoice_fields, parse_event

H = {"X-API-Key": "test-key", "X-Acting-User": "zoho"}
INV = {"invoice_id": "99", "invoice_number": "INV-1", "customer_id": "7", "customer_name": "Hann", "status": "Overdue",
       "date": "2026-11-01", "due_date": "2026-11-16", "total": "1000", "balance": 400.5, "currency_code": "PHP"}  # fmt: skip


def test_parser_accepts_the_shapes_zoho_produces():
    for body in ({"invoice": INV}, {"JSONString": json.dumps({"invoice": INV})}, INV):
        ev = parse_event(body)
        assert (ev["source"], ev["kind"], ev["record_id"]) == ("inventory", "invoice", "99")
    assert parse_event({"invoice": INV, "action": "deleted"})["action"] == "delete"
    assert parse_event({"account": {"id": "5", "Account_Name": "X"}})["kind"] == "account"
    assert parse_event({"hello": 1})["kind"] == "unknown"
    f = invoice_fields(INV)
    assert (
        f["balance"] == 400.5
        and f["total"] == 1000.0
        and f["status"] == "overdue"
        and f["due_date"] == "2026-11-16"
    )


@pytest.fixture()
def client(db):
    from app.main import create_app

    return TestClient(create_app())


def _mode(db, mode):
    from app.models import FeatureSwitch

    db.get(FeatureSwitch, "wave2.zoho_sync").mode = mode
    db.commit()


def test_refused_on_n8n_logged_only_on_shadow_applied_on_core(client, db):
    from app.models import Invoice, ZohoEvent

    assert client.post("/v1/zoho/events", json={"invoice": INV}, headers=H).status_code == 409
    _mode(db, "shadow")
    r = client.post("/v1/zoho/events", json={"invoice": INV}, headers=H).json()
    assert r["applied"] is False and db.query(ZohoEvent).count() == 1 and db.query(Invoice).count() == 0
    _mode(db, "core")
    assert client.post("/v1/zoho/events", json={"invoice": INV}, headers=H).json()["applied"] is True
    inv = db.get(Invoice, "99")
    assert float(inv.balance) == 400.5 and inv.deleted is False
    client.post("/v1/zoho/events", json={"invoice": {**INV, "balance": 0, "status": "paid"}}, headers=H)
    db.expire_all()
    assert float(db.get(Invoice, "99").balance) == 0
    client.post("/v1/zoho/events", json={"invoice": INV, "action": "delete"}, headers=H)
    db.expire_all()
    assert db.get(Invoice, "99").deleted is True
    s = client.get("/v1/zoho/status", headers=H).json()
    assert s["collectible"] == 0 and s["events_by_kind"]["invoice"] == 4


def test_account_event_updates_the_filter_fields_and_unknown_is_only_logged(client, db):
    from app.models import CrmAccount

    _mode(db, "core")
    acct = {
        "id": "5",
        "Account_Name": "Hann Philippines, Inc.",
        "Customer_Status": "Inactive",
        "Channel": "Key Accounts",
    }
    assert client.post("/v1/zoho/events", json={"account": acct}, headers=H).json()["applied"] is True
    assert db.get(CrmAccount, "5").customer_status == "Inactive"
    r = client.post("/v1/zoho/events", json={"nothing": 1}, headers=H).json()
    assert r["kind"] == "unknown" and r["applied"] is False


def test_voided_invoices_are_not_in_the_open_balance(client, db):
    _mode(db, "core")
    client.post("/v1/zoho/events", json={"invoice": INV}, headers=H)
    client.post(
        "/v1/zoho/events",
        json={"invoice": {**INV, "invoice_id": "100", "status": "void", "balance": 50}},
        headers=H,
    )
    s = client.get("/v1/zoho/status", headers=H).json()
    assert s["invoices_stored"] == 2 and s["collectible_total"] == 400.5


def _feed(client, pages_by_filter, status=200):
    import httpx

    from app.api.zoho import get_feed_client

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-feed-secret"] == "feed-secret"
        b = json.loads(request.content)
        pages = pages_by_filter.get(b["filter"], [[]])
        i = b["page"] - 1
        return httpx.Response(
            status, json={"invoices": pages[i], "next_page": b["page"] + 1 if i + 1 < len(pages) else None}
        )

    client.app.dependency_overrides[get_feed_client] = lambda: httpx.Client(
        transport=httpx.MockTransport(handler)
    )


def test_invoice_sync_pages_loads_and_closes_what_is_no_longer_open(client, db, monkeypatch):
    from app.config import get_settings
    from app.models import Invoice

    monkeypatch.setenv("ACCOUNTS_FEED_SECRET", "feed-secret")
    get_settings.cache_clear()

    def mk(n, bal=100):
        return {**INV, "invoice_id": str(n), "invoice_number": f"I{n}", "balance": bal, "status": "overdue"}

    try:
        _feed(client, {"Status.Unpaid": [[mk(1), mk(2)], [mk(3)]], "Status.OverDue": [[mk(2)]]})
        assert client.post("/v1/invoices/sync", json={"dry_run": True}, headers=H).json()["open_in_zoho"] == 3
        assert client.post("/v1/invoices/sync", json={}, headers=H).status_code == 409  # switch not on core
        _mode(db, "core")
        r = client.post("/v1/invoices/sync", json={}, headers=H).json()
        assert r["synced"] == 3 and r["feed_calls"] == 4 and db.query(Invoice).count() == 3
        _feed(client, {"Status.Unpaid": [[mk(1), mk(2)]]})  # invoice 3 was paid meanwhile
        r = client.post("/v1/invoices/sync", json={}, headers=H).json()
        db.expire_all()
        assert (
            r["closed"] == 1
            and db.get(Invoice, "3").status == "closed"
            and float(db.get(Invoice, "3").balance) == 0
        )
        _feed(client, {}, status=500)
        assert client.post("/v1/invoices/sync", json={}, headers=H).status_code == 502
    finally:
        client.app.dependency_overrides.clear()
        get_settings.cache_clear()


def test_small_leftover_balances_are_ignored_by_the_business_rule(client, db):
    from app.domain.invoice_rules import is_collectible

    assert is_collectible(600, 60000, "overdue") is False  # 1% withholding leftover
    assert is_collectible(660, 60000, "overdue") is True  # exactly 1.1%
    assert is_collectible(19.24, 32477, "overdue") is False
    assert is_collectible(5000, 36703.8, "overdue") is True
    assert is_collectible(0, 100, "overdue") is False and is_collectible(50, 0, "overdue") is True
    assert (
        is_collectible(500, 1000, "void") is False
        and is_collectible(500, 1000, "overdue", deleted=True) is False
    )
    _mode(db, "core")
    client.post("/v1/zoho/events", json={"invoice": {**INV, "total": 60000, "balance": 600}}, headers=H)
    s = client.get("/v1/zoho/status", headers=H).json()
    assert s["collectible"] == 0 and s["ignored_small_balance"] == 1 and s["ignored_total"] == 600.0
