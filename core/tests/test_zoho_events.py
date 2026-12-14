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


def test_invoice_sync_loads_and_closes_what_is_no_longer_open(client, db, monkeypatch):
    import httpx

    from app.api import zoho as zoho_api
    from app.config import get_settings
    from app.models import Invoice

    for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "x")
    get_settings.cache_clear()

    def mk(n, bal=100):
        return {**INV, "invoice_id": str(n), "invoice_number": f"I{n}", "balance": bal, "status": "overdue"}

    def zoho(invoices, fail=False):
        class Fake:
            def open_invoices(self):
                if fail:
                    raise httpx.ConnectError("down")
                return [("Status.Unpaid", i) for i in invoices]

        monkeypatch.setattr(zoho_api, "zoho_factory", lambda s: Fake())

    try:
        zoho([mk(1), mk(2), mk(3), mk(2)])
        assert client.post("/v1/invoices/sync", json={"dry_run": True}, headers=H).json()["open_in_zoho"] == 3
        assert client.post("/v1/invoices/sync", json={}, headers=H).status_code == 409  # switch not on core
        _mode(db, "core")
        r = client.post("/v1/invoices/sync", json={}, headers=H).json()
        assert r["synced"] == 3 and db.query(Invoice).count() == 3
        zoho([mk(1), mk(2)])  # invoice 3 was paid meanwhile
        r = client.post("/v1/invoices/sync", json={}, headers=H).json()
        db.expire_all()
        assert (
            r["closed"] == 1
            and db.get(Invoice, "3").status == "closed"
            and float(db.get(Invoice, "3").balance) == 0
        )
        zoho([], fail=True)
        assert client.post("/v1/invoices/sync", json={}, headers=H).status_code == 502
    finally:
        get_settings.cache_clear()


def test_small_leftover_balances_are_ignored_by_the_business_rule(client, db):
    from app.domain.invoice_rules import is_collectible

    assert is_collectible(600, 60000, "overdue") is False  # 1% withholding leftover
    assert is_collectible(660, 60000, "overdue") is False  # exactly 1.1%: ignored, like n8n
    assert is_collectible(700, 60000, "overdue") is True  # 1.17% -> 1.2%: kept
    assert is_collectible(19.24, 32477, "overdue") is False
    assert is_collectible(5000, 36703.8, "overdue") is True
    assert is_collectible(0, 100, "overdue") is False and is_collectible(50, 0, "overdue") is False
    assert (
        is_collectible(500, 1000, "void") is False
        and is_collectible(500, 1000, "overdue", deleted=True) is False
    )
    _mode(db, "core")
    client.post("/v1/zoho/events", json={"invoice": {**INV, "total": 60000, "balance": 600}}, headers=H)
    s = client.get("/v1/zoho/status", headers=H).json()
    assert s["collectible"] == 0 and s["ignored_small_balance"] == 1 and s["ignored_total"] == 600.0


def test_summary_groups_collectible_invoices_per_customer_and_marks_overdue(client, db):
    from app.models import Invoice

    def mk(n, cust, bal, due, total=1000):
        db.add(Invoice(invoice_id=str(n), invoice_number=f"INV{n}", customer_id=cust, customer_name=f"C{cust}",
                       status="overdue", due_date=due, total=total, balance=bal, raw={}))  # fmt: skip

    mk(1, "a", 500, "2026-11-01")
    mk(2, "a", 300, "2026-12-20")
    mk(3, "a", 5, "2026-10-01")  # 0.5% of the total: ignored
    mk(4, "b", 200, "2026-11-15")
    db.commit()
    out = client.get("/v1/invoices/summary?today=2026-12-02", headers=H).json()
    assert out["customers"] == 2
    assert out["open_total"] == 1000.0 and out["overdue_total"] == 700.0
    a = next(r for r in out["rows"] if r["customer_id"] == "a")
    assert (a["open_count"], a["overdue_count"], a["oldest_due"]) == (2, 1, "2026-11-01")


def test_refresh_calls_both_syncs_and_survives_a_failure(monkeypatch):
    import httpx

    from app import refresh

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("accounts/sync"):
            raise httpx.ConnectError("down")
        return httpx.Response(409, text="wave2.zoho_sync is on 'n8n'")

    out = refresh.run_once("http://x", "k", httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == ["/v1/accounts/sync", "/v1/invoices/sync", "/v1/contacts/sync", "/v1/sales-team/sync"]
    assert out["accounts"].startswith("failed") and out["invoices"].startswith("409")


def _zoho_transport():
    import httpx

    calls = {"token": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method in ("GET", "POST")  # nothing here may change a record in Zoho
        path = request.url.path
        if path == "/oauth/v2/token":
            calls["token"] += 1
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        assert request.headers["authorization"] == "Zoho-oauthtoken t"
        if path == "/inventory/v1/invoices":
            q = request.url.params
            page = int(q["page"])
            inv = {"invoice_id": f"{q['filter_by']}-{page}", "invoice_number": "X", "customer_id": "c",
                   "customer_name": "C", "status": "overdue", "date": "2026-11-01", "due_date": "2026-11-15",
                   "total": 1000, "balance": 500}  # fmt: skip
            return httpx.Response(200, json={"invoices": [inv], "page_context": {"has_more_page": page < 2}})
        if path == "/crm/v6/Accounts":
            first = "page_token" not in request.url.params
            rec = {"id": "a1" if first else "a2", "Account_Name": "A", "Customer_Status": "Active",
                   "Parent_Account": {"name": "P", "id": "9"}}  # fmt: skip
            info = {"more_records": first, "next_page_token": "n"}
            return httpx.Response(200, json={"data": [rec], "info": info})
        return httpx.Response(404)

    return httpx.MockTransport(handler), calls


def test_direct_zoho_connection_reads_invoices_and_accounts_without_n8n(client, db, monkeypatch):
    import httpx

    from app.api import zoho as zoho_api
    from app.config import get_settings
    from app.models import CrmAccount, Invoice
    from app.zoho_client import ZohoClient

    _mode(db, "core")
    for k, v in (("ZOHO_CLIENT_ID", "i"), ("ZOHO_CLIENT_SECRET", "s"), ("ZOHO_REFRESH_TOKEN", "r"),
                 ("ZOHO_ORG_ID", "1")):  # fmt: skip
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    transport, calls = _zoho_transport()
    monkeypatch.setattr(zoho_api, "zoho_factory", lambda s: ZohoClient(s, httpx.Client(transport=transport)))
    try:
        r = client.post("/v1/invoices/sync", json={}, headers=H)
        assert r.status_code == 200, r.text
        assert r.json()["synced"] == 6  # 3 filters x 2 pages
        r = client.post("/v1/accounts/sync", json={}, headers=H)
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 2
    finally:
        get_settings.cache_clear()
    assert (
        db.query(Invoice).count() == 6 and calls["token"] == 1
    )  # one token for both syncs and all pages: Zoho limits token refreshes
    assert db.query(CrmAccount).filter_by(zoho_id="a1").one().parent_account == "P"


def test_direct_zoho_refused_token_is_a_clear_502(client, db, monkeypatch):
    import httpx

    from app.api import zoho as zoho_api
    from app.config import get_settings
    from app.zoho_client import ZohoClient

    _mode(db, "core")
    for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "x")
    get_settings.cache_clear()
    bad = httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "invalid_code"}))
    monkeypatch.setattr(zoho_api, "zoho_factory", lambda s: ZohoClient(s, httpx.Client(transport=bad)))
    try:
        r = client.post("/v1/invoices/sync", json={}, headers=H)
    finally:
        get_settings.cache_clear()
    assert r.status_code == 502 and "invalid_code" in r.text


def test_round_off_rule_matches_n8n_to_one_decimal():
    from app.domain.invoice_rules import is_collectible

    def ok(bal, total=10000):
        return is_collectible(bal, total, "overdue")

    assert not ok(113)  # 1.13% -> 1.1% -> ignored (n8n's own example)
    assert not ok(110)  # exactly 1.1% -> ignored
    assert ok(116)  # 1.16% -> 1.2% -> kept
    assert ok(115)  # 1.15% -> 1.2% (halves up) -> kept
    assert not ok(500, 0)  # no usable total -> dropped, like n8n


def test_due_date_uses_counter_date_plus_the_invoices_own_terms():
    from app.domain.invoice_rules import counter_date, rule_due_date

    assert (
        rule_due_date("2026-08-28", "2026-10-07") == "2026-10-07"
    )  # not countered: Zoho's due date (n8n's example, 40 days)
    assert (
        rule_due_date("2026-08-28", "2026-10-07", "2026-09-10") == "2026-10-20"
    )  # counter date + the same 40 days
    assert rule_due_date("", "2026-10-07") == "2026-10-07"
    raw = {"custom_fields": [{"customfield_id": "4489499000108697487", "value": "2026-09-10"}]}
    assert counter_date(raw) == "2026-09-10" and counter_date({}) == ""


def test_the_record_as_text_in_a_payload_field_is_read():
    """Zoho's webhooks post `payload=<the JSON as text>` (the shape production received on 2026-12-10)."""
    ev = parse_event({"payload": json.dumps({"invoice": INV})})
    assert ev["kind"] == "invoice" and ev["record_id"] == INV["invoice_id"]
    acc = parse_event({"payload": json.dumps({"account": {"id": "9", "Account_Name": "ACME"}})})
    assert acc["kind"] == "account" and acc["record_id"] == "9"


def test_a_payload_that_is_not_json_stays_unknown():
    assert parse_event({"payload": "not json"})["kind"] == "unknown"


def test_an_account_event_changes_only_the_fields_it_carries(client, db):
    """The CRM rule sends status/channel/level, not the parent or Bill to parent: those must survive the event."""
    from app.models import CrmAccount

    _mode(db, "core")
    db.add(CrmAccount(zoho_id="5", name="Branch A", name_key="branch a", customer_status="Active", channel="Retail",
                      bill_to_parent=True, parent_account="Parent Co", parent_account_id="1",
                      collection_schedule=["Friday"], credit_terms="Net 30"))  # fmt: skip
    db.commit()
    acct = {"id": "5", "Account_Name": "Branch A", "Customer_Status": "Inactive", "Channel": "Key Accounts"}
    client.post("/v1/zoho/events", json={"payload": json.dumps({"account": acct})}, headers=H)
    db.expire_all()
    a = db.get(CrmAccount, "5")
    assert (a.customer_status, a.channel) == ("Inactive", "Key Accounts")
    assert (a.bill_to_parent, a.parent_account, a.parent_account_id) == (True, "Parent Co", "1")
    assert a.collection_schedule == ["Friday"] and a.credit_terms == "Net 30"


def test_a_merge_field_zoho_left_empty_does_not_blank_a_stored_value(client, db):
    from app.models import CrmAccount

    _mode(db, "core")
    db.add(
        CrmAccount(
            zoho_id="6", name="Acme", name_key="acme", customer_status="Active", account_level="Branch"
        )
    )
    db.commit()
    client.post(
        "/v1/zoho/events",
        json={"account": {"id": "6", "Account_Name": "Acme", "Account_Level": ""}},
        headers=H,
    )
    db.expire_all()
    assert db.get(CrmAccount, "6").account_level == "Branch"
