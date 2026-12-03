import httpx
import pytest
from fastapi.testclient import TestClient

from app.domain.contact_pick import credit_terms, directory_entry, pick_contact

H = {"X-API-Key": "test-key", "X-Acting-User": "Prince"}


def c(id, of=None, primary=False, modified="2026-01-01", mobile="", phone="", email=""):
    return {"id": id, "full_name": f"P{id}", "contact_of": of or [], "is_primary": primary, "modified_time": modified,
            "mobile": mobile, "phone": phone, "email": email}  # fmt: skip


def pc(branch, linked=None, parent=None):
    best, source = pick_contact(branch, linked, parent)
    return (best["id"] if best else None), source


def test_contact_rule_order_is_n8ns_four_steps():
    # 1 branch Accounting > 2 parent Accounting > 3 branch Primary > 4 parent Primary > none
    assert pc([c("1", ["Accounting"]), c("2", primary=True)], None, [c("3", ["Accounting"])]) == (
        "1",
        "branch account (Accounting)",
    )
    assert pc([c("2", primary=True)], None, [c("3", ["Accounting"])]) == ("3", "parent account (Accounting)")
    assert pc([c("2", primary=True)], None, [c("4", primary=True)]) == ("2", "branch account (Primary)")
    assert pc([c("5")], None, [c("4", primary=True)]) == ("4", "parent account (Primary)")
    assert pc([c("5")], None, [c("6")]) == (None, "none")
    assert pc([], c("9", primary=True)) == (
        "9",
        "branch account (Primary)",
    )  # the Inventory-linked contact, if it qualifies
    assert pc([], c("9")) == (None, "none")


def test_ties_go_to_both_accounting_and_primary_then_newest():
    assert pc([c("1", ["Accounting"], modified="2026-05-01"), c("2", ["Accounting"], True)])[0] == "2"
    assert (
        pc([c("1", ["Accounting"], modified="2026-01-01"), c("2", ["Accounting"], modified="2026-06-01")])[0]
        == "2"
    )


def test_phone_is_mobile_else_phone_digits_and_inventory_fills_gaps():
    best = c("1", ["Accounting"], mobile="+63 917-123-4567", email="a@x.ph")
    e = directory_entry("cust", "Cust", {}, [best], None, {"credit_terms": "Net 30", "credit_limit": 5000})
    assert e["contact_source"] == "branch account (Accounting)"
    assert e["phone"] == "639171234567" and e["email"] == "a@x.ph" and e["credit_days"] == 30
    e = directory_entry("cust", "Cust", {"mobile": "0917", "email": "inv@x.ph"}, [], None, None)
    assert e["phone"] == "0917" and e["email"] == "inv@x.ph" and e["crm_linked"] is False


def test_credit_terms_come_from_the_crm_account_else_inventory():
    assert credit_terms("Net 45", 30, "Net 30") == (45, "Net 45")
    assert credit_terms("COD", 30, "Net 30") == (30, "Net 30")
    assert credit_terms("", None, "") == (None, "")


@pytest.fixture()
def client(db):
    from app.main import create_app

    return TestClient(create_app())


def _transport():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method in ("GET", "POST")
        path = request.url.path
        if path == "/oauth/v2/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if path == "/crm/v6/Contacts":
            rec = {"id": "k1", "Full_Name": "Ana Cruz", "Mobile": "0917 111", "Email": "ana@x.ph",
                   "Contact_of": ["Accounting"], "Account_Primary_Contact": True, "Modified_Time": "2026-11-01",
                   "Account_Name": {"id": "acc1", "name": "Resto"}}  # fmt: skip
            return httpx.Response(200, json={"data": [rec], "info": {"more_records": False}})
        if path.startswith("/inventory/v1/contacts/"):
            cid = path.rsplit("/", 1)[1]
            body = {"contact": {"contact_name": "Resto BGC", "zcrm_contact_id": "k1", "zcrm_account_id": "acc1",
                                "payment_terms": 30, "payment_terms_label": "Net 30", "email": "inv@x.ph"}}  # fmt: skip
            return httpx.Response(200, json=body) if cid == "cust1" else httpx.Response(404)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_contact_sync_and_directory(client, db, monkeypatch):
    from app.api import zoho as zoho_api
    from app.config import get_settings
    from app.models import CrmAccount, FeatureSwitch, Invoice
    from app.zoho_client import ZohoClient

    db.merge(FeatureSwitch(key="wave2.zoho_sync", mode="core"))
    db.add(CrmAccount(zoho_id="acc1", name="Resto", name_key="resto", parent_account="Resto Group",
                      credit_terms="Net 15", credit_limit=1000, owner_name="Tanya"))  # fmt: skip
    for n, cust in ((1, "cust1"), (2, "cust2")):
        db.add(Invoice(invoice_id=str(n), invoice_number=f"I{n}", customer_id=cust, customer_name=f"Name {cust}",
                       status="overdue", total=1000, balance=500, raw={}))  # fmt: skip
    db.commit()
    for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN", "ZOHO_CALL_GAP_SECONDS"):
        monkeypatch.setenv(k, "0" if k.endswith("SECONDS") else "x")
    get_settings.cache_clear()
    monkeypatch.setattr(
        zoho_api, "zoho_factory", lambda s: ZohoClient(s, httpx.Client(transport=_transport()))
    )
    try:
        dry = client.post("/v1/contacts/sync", json={"dry_run": True}, headers=H).json()
        assert dry["customers_to_read"] == 2 and dry["crm_contacts"] == 1
        r = client.post("/v1/contacts/sync", json={}, headers=H)
        assert r.status_code == 200, r.text
        assert r.json()["failed_reads"] == 1  # cust2 is unknown to Zoho (404): skipped, the run goes on
        out = client.get("/v1/customers/directory", headers=H).json()
    finally:
        get_settings.cache_clear()
    row = next(x for x in out["rows"] if x["customer_id"] == "cust1")
    assert (
        row["contact_person"] == "Ana Cruz"
        and row["phone"] == "0917111"
        and row["parent_name"] == "Resto Group"
    )
    assert row["credit_days"] == 15 and row["ar_owner"] == "Tanya"  # the CRM account's terms win
    assert out["customers"] == 2 and out["inventory_not_read_yet"] == 1


def test_contact_sync_needs_the_zoho_keys(client, db):
    from app.models import FeatureSwitch

    db.merge(FeatureSwitch(key="wave2.zoho_sync", mode="core"))
    db.commit()
    assert client.post("/v1/contacts/sync", json={}, headers=H).status_code == 503


def test_contact_parity_compares_email_or_phone_per_client():
    from app.tools.contact_parity import classify, compare, tail

    assert tail("0917 123 4567") == tail("+63 917 123 4567") == "9171234567"
    b = [
        {
            "customer_id": "c1",
            "email": "A@x.ph",
            "phone": "639171234567",
            "contact_person": "Ana",
            "contact_source": "x",
        }
    ]
    assert classify({"email": "a@x.ph", "phone": ""}, b) == "same"
    assert classify({"email": "", "phone": "09171234567"}, b) == "same"
    assert classify({"email": "z@x.ph", "phone": "0999999999"}, b) == "different"
    assert classify({"email": "", "phone": ""}, b) == "n8n has no contact, backend has one"
    assert (
        classify({"email": "a@x.ph"}, [{"email": "", "phone": ""}]) == "backend has no contact, n8n has one"
    )
    assert classify({"email": "a@x.ph"}, []).startswith("no backend customer")
    rows = [{"client_name": "R", "branch_customer_ids": "c1", "email": "a@x.ph"}, {"status": "INACTIVE"}]
    assert compare(rows, b)["result"] == {"same": 1}


def test_directory_summary_counts_the_contact_sources():
    from app.tools.contact_parity import summary

    full = {"customers": 2, "with_email": 1, "with_phone": 1, "without_contact_details": 1, "not_linked_to_crm": 1,
            "inventory_not_read_yet": 0, "rows": [{"contact_source": "none"}, {"contact_source": "parent account (Accounting)"}]}  # fmt: skip
    assert summary(full)["contact_chosen_from"] == {"none": 1, "parent account (Accounting)": 1}


def test_clients_built_endpoint_groups_by_parent_and_contact(client, db):
    from app.models import CrmAccount, CrmContact, InventoryCustomer, Invoice

    db.add(CrmAccount(zoho_id="acc1", name="Resto A", name_key="resto a", parent_account="Resto Group"))
    db.add(
        CrmContact(id="k1", account_id="acc1", full_name="Ana", email="ap@x.ph", contact_of=["Accounting"])
    )
    db.add(InventoryCustomer(customer_id="c1", contact_name="Resto A", zcrm_account_id="acc1"))
    db.add(Invoice(invoice_id="1", invoice_number="I1", customer_id="c1", customer_name="Resto A", status="overdue",
                   invoice_date="2026-11-01", due_date="2026-11-15", total=1000, balance=500, raw={}))  # fmt: skip
    db.commit()
    out = client.get("/v1/clients/built?today=2026-12-03", headers=H).json()
    assert out["clients"] == 1 and out["with_contact"] == 1 and out["total"] == 500.0
    assert out["rows"][0]["client_id"] == "RESTO GROUP___ap@x.ph" and out["rows"][0]["overdue_total"] == 500.0
