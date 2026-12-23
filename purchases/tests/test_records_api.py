"""Read API for the Purchases pages: lists with filters and paging, details with lines and related documents."""

import datetime as dt
from decimal import Decimal

import pytest

from app.models import (
    Bill,
    BillPurchaseOrder,
    LineItem,
    PaymentBill,
    PurchaseOrder,
    Vendor,
    VendorBankAccount,
    VendorPayment,
)

ORG = "826683343"


@pytest.fixture()
def data(db):
    v1 = Vendor(
        zoho_org_id=ORG, zoho_id="V1", contact_name="Acme Supply", email="ap@acme.example", status="active"
    )
    v2 = Vendor(zoho_org_id=ORG, zoho_id="V2", contact_name="Bravo Foods", status="inactive")
    db.add_all([v1, v2])
    db.flush()
    po = PurchaseOrder(zoho_org_id=ORG, zoho_id="PO1", purchaseorder_number="PO-0001", vendor_id=v1.id,
                       date=dt.date(2026, 12, 1), status="billed", total=Decimal("224.00"))  # fmt: skip
    b1 = Bill(zoho_org_id=ORG, zoho_id="B1", bill_number="BILL-1", vendor_id=v1.id, date=dt.date(2026, 12, 2),
              status="partially_paid", total=Decimal("224.00"), balance=Decimal("24.00"))  # fmt: skip
    b2 = Bill(zoho_org_id=ORG, zoho_id="B2", bill_number="BILL-2", vendor_id=v2.id, date=dt.date(2026, 12, 5),
              status="open", total=Decimal("500.50"), balance=Decimal("500.50"))  # fmt: skip
    gone = Bill(zoho_org_id=ORG, zoho_id="B3", bill_number="BILL-3", vendor_id=v1.id, date=dt.date(2026, 12, 6),
                status="open", total=Decimal("1"), deleted_in_zoho=True)  # fmt: skip
    pay = VendorPayment(zoho_org_id=ORG, zoho_id="P1", payment_number="PM-1", vendor_id=v1.id,
                        date=dt.date(2026, 12, 6), amount=Decimal("200.00"))  # fmt: skip
    db.add_all([po, b1, b2, gone, pay])
    db.flush()
    db.add_all([
        BillPurchaseOrder(bill_id=b1.id, purchaseorder_id=po.id),
        PaymentBill(payment_id=pay.id, bill_id=b1.id, amount_applied=Decimal("200.00")),
        LineItem(parent_type="bill", parent_id=b1.id, name="Frozen Salmon", quantity=Decimal("2"),
                 rate=Decimal("100"), item_total=Decimal("200.00"), item_order=0),
        VendorBankAccount(zoho_org_id=ORG, zoho_id="BA1", vendor_id=v1.id, bank_name="BDO", account_number_last4="7890",
                          raw={"account_number": "****7890"}),
    ])  # fmt: skip
    db.commit()
    return {"v1": v1.id, "v2": v2.id, "po": po.id, "b1": b1.id, "pay": pay.id}


def test_lists_need_the_service_key(client, data):
    assert client.get("/v1/purchases/bills", headers={"X-API-Key": "nope"}).status_code == 401


def test_bills_list_newest_first_with_vendor_names_and_without_deleted_or_raw(client, data):
    body = client.get("/v1/purchases/bills").json()
    assert body["total"] == 2
    assert [b["bill_number"] for b in body["items"]] == ["BILL-2", "BILL-1"]
    assert body["items"][1]["vendor_name"] == "Acme Supply"
    assert body["items"][0]["balance"] == "500.50"
    assert "raw" not in body["items"][0]
    assert {s["status"] for s in body["statuses"]} == {"open", "partially_paid"}


def test_filters_search_and_paging(client, data):
    assert client.get("/v1/purchases/bills", params={"status": "open"}).json()["total"] == 1
    assert (
        client.get("/v1/purchases/bills", params={"q": "bravo"}).json()["items"][0]["bill_number"] == "BILL-2"
    )
    assert client.get("/v1/purchases/bills", params={"vendor_id": data["v1"]}).json()["total"] == 1
    r = client.get("/v1/purchases/bills", params={"date_from": "2026-12-03"}).json()
    assert [b["bill_number"] for b in r["items"]] == ["BILL-2"]
    p = client.get("/v1/purchases/bills", params={"per_page": 1, "page": 2, "sort": "bill_number"}).json()
    assert p["total"] == 2 and [b["bill_number"] for b in p["items"]] == ["BILL-2"]
    assert client.get("/v1/purchases/bills", params={"include_deleted": True}).json()["total"] == 3


def test_bad_module_or_sort_is_refused(client, data):
    assert client.get("/v1/purchases/invoices").status_code == 404
    assert client.get("/v1/purchases/bills", params={"sort": "raw"}).status_code == 400


def test_bill_detail_has_lines_vendor_po_and_payments(client, data):
    body = client.get(f"/v1/purchases/bills/{data['b1']}").json()
    assert body["record"]["bill_number"] == "BILL-1" and body["vendor"]["name"] == "Acme Supply"
    assert body["lines"][0]["name"] == "Frozen Salmon" and body["lines"][0]["item_total"] == "200.00"
    assert body["purchase_orders"][0]["number"] == "PO-0001"
    assert body["payments"][0]["number"] == "PM-1" and body["payments"][0]["amount_applied"] == "200.00"


def test_po_and_payment_details_point_back_to_the_bill(client, data):
    assert client.get(f"/v1/purchases/purchase_orders/{data['po']}").json()["bills"][0]["number"] == "BILL-1"
    assert client.get(f"/v1/purchases/vendor_payments/{data['pay']}").json()["bills"][0]["number"] == "BILL-1"


def test_vendor_detail_shows_bank_last4_only(client, data):
    body = client.get(f"/v1/purchases/vendors/{data['v1']}").json()
    bank = body["bank_accounts"][0]
    assert bank["account_number_last4"] == "7890" and "raw" not in bank


def test_vendor_transactions_and_open_balance(client, data):
    body = client.get(f"/v1/purchases/vendors/{data['v1']}/transactions").json()
    assert body["modules"]["bills"]["count"] == 1  # the deleted bill is not counted
    assert body["modules"]["purchase_orders"]["recent"][0]["number"] == "PO-0001"
    assert body["open_bills_balance"] == "24.00"


def test_sync_status_still_works_next_to_the_record_routes(client, data):
    assert client.get("/v1/purchases/sync/status").status_code == 200


def test_lists_carry_account_names_and_the_vendor_number(client, db, data):
    from app.models import Account, Expense

    db.execute(
        __import__("sqlalchemy").text(
            "update pur_vendors set raw = '{\"contact_number\": \"RGFV-00640\"}' where zoho_id = 'V1'"
        )
    )
    a = Account(zoho_org_id=ORG, zoho_id="A1", account_name="Fuel/Mileage Expenses")
    db.add(a)
    db.flush()
    db.add(
        Expense(
            zoho_org_id=ORG, zoho_id="E1", date=dt.date(2026, 12, 8), account_id=a.id, total=Decimal("99")
        )
    )
    db.commit()
    v = client.get("/v1/purchases/vendors", params={"q": "acme"}).json()["items"][0]
    assert v["vendor_number"] == "RGFV-00640"
    e = client.get("/v1/purchases/expenses").json()["items"][0]
    assert e["account_name"] == "Fuel/Mileage Expenses"


def test_bills_summary_like_zohos_bar(client, db, data):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    db.add_all([
        Bill(zoho_org_id=ORG, zoho_id="S1", bill_number="S-1", status="open", balance=Decimal("100"), due_date=today),
        Bill(zoho_org_id=ORG, zoho_id="S2", bill_number="S-2", status="overdue", balance=Decimal("50"),
             due_date=today - dt.timedelta(days=6)),
        Bill(zoho_org_id=ORG, zoho_id="S3", bill_number="S-3", status="open", balance=Decimal("25"),
             due_date=today + dt.timedelta(days=10)),
        Bill(zoho_org_id=ORG, zoho_id="S4", bill_number="S-4", status="paid", balance=Decimal("0"), due_date=today),
    ])  # fmt: skip
    db.commit()
    s = client.get("/v1/purchases/summary/bills").json()
    assert (
        s["due_today"] == "100.00" and s["overdue"] == "50.00" and s["due_within_30_days"] == "125.00"
    )  # today's too
    assert s["total_outstanding"] == "699.50"  # 24 + 500.50 from the fixture + 175
    b = next(x for x in client.get("/v1/purchases/bills", params={"q": "S-2"}).json()["items"])
    assert b["overdue_days"] == 6


def test_details_show_branch_approval_custom_fields_and_line_warehouse(client, db, data):
    po = db.get(PurchaseOrder, data["po"])
    po.raw = {
        "branch_name": "Rare Global Food Trading Corp.",
        "submitted_by_name": "EUNICE", "approver_name": "JOHN",
        "custom_fields": [{"label": "Check Issued", "value": "true"}, {"label": "Empty", "value": ""}],
        "delivery_address": {"address": "Governors Drive", "city": "Carmona", "country": "Philippines"},
        "line_items": [{"line_item_id": "L1", "sku": "RGF-B062", "warehouse_name": "Mets Cold Storage"}],
    }  # fmt: skip
    db.add(
        LineItem(
            parent_type="purchase_order", parent_id=po.id, zoho_line_item_id="L1", name="BEEF", item_order=0
        )
    )
    db.commit()
    body = client.get(f"/v1/purchases/purchase_orders/{po.id}").json()
    r = body["record"]
    assert r["branch_name"] == "Rare Global Food Trading Corp." and r["submitted_by"] == "EUNICE"
    assert r["custom_fields"] == [{"label": "Check Issued", "value": "true"}]
    assert r["delivery_address"] == ["Governors Drive", "Carmona", "Philippines"]
    assert body["lines"][0]["sku"] == "RGF-B062" and body["lines"][0]["warehouse_name"] == "Mets Cold Storage"


def test_detail_extras_read_attachments_history_and_withholding_from_zohos_record():
    """Shaped like a real bill from Rare Global Food's Zoho Books (22 Dec 2026), shortened."""
    import datetime as dt
    import types

    from app.api.zoho_view import detail_extras

    raw = {
        "created_time": "2026-11-23T11:36:21+0800",
        "submitted_date": "2026-11-23",
        "approval_path": [{"name": "RECHEL DEMEGILLO", "status": "approved", "approved_date": "2026-11-26",
                           "email": "ap@example.com", "photo_url": "https://x/photo"}],
        "approvers": [{"approver_name": "RECHEL DEMEGILLO", "status": "approved", "approver_email": "ap@example.com"}],
        "last_modified_time": "2026-12-22T10:12:41+0800",
        "documents": [{"file_name": "106647.jpg", "file_type": "jpg", "file_size_formatted": "1.6 MB",
                       "uploaded_on": "23 Nov 2026 11:36 AM", "document_id": "D1"}],
        "tds_summary": [{"tds_name": "Service", "tds_percentage": 2, "tds_amount": 71.88}],
    }  # fmt: skip
    row = types.SimpleNamespace(raw=raw, due_date=dt.date(2026, 12, 20), balance=1, status="overdue",
                                vendor_id=None, date=dt.date(2026, 11, 20))  # fmt: skip
    x = detail_extras("bills", row)
    assert [e["what"] for e in x["history"]] == [
        "Created", "Submitted for approval", "Approved", "Last changed in Zoho"
    ]  # fmt: skip
    assert x["history"][2]["by"] == "RECHEL DEMEGILLO" and x["approved_by"] == "RECHEL DEMEGILLO"
    assert x["attachments"] == [
        {
            "file_name": "106647.jpg",
            "file_type": "jpg",
            "size": "1.6 MB",
            "uploaded_on": "23 Nov 2026 11:36 AM",
        }
    ]
    assert x["withholding"] == [{"name": "Service", "percentage": 2, "amount": 71.88}]
    assert "@" not in str(x) and "photo" not in str(x)  # no emails or photos


def test_bills_views_sorting_and_posting_date_are_zohos(client, db, data):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()

    def bill(n, status, balance, due, created, posted="2026-12-22"):
        return Bill(zoho_org_id=ORG, zoho_id=n, bill_number=n, status=status, balance=Decimal(balance),
                    due_date=today + dt.timedelta(days=due), date=dt.date(2026, 11, 27),
                    raw={"created_time": created, "txn_value_date": posted, "attachment_name": "a.jpg"})  # fmt: skip

    db.add_all([
        bill("V-late", "open", "10", -1, "2099-01-04T09:00:00+0800"),  # stored "open", but past due by now
        bill("V-open", "open", "10", 5, "2099-01-03T09:00:00+0800", "2026-12-01"),
        bill("V-part", "partially_paid", "5", 5, "2099-01-02T09:00:00+0800"),
        bill("V-pend", "pending_approval", "10", -1, "2099-01-01T09:00:00+0800"),
    ])  # fmt: skip
    db.commit()

    def numbers(**params):
        r = client.get("/v1/purchases/bills", params={"q": "V-", **params})
        assert r.status_code == 200, r.text
        return [b["bill_number"] for b in r.json()["items"]]

    assert numbers() == ["V-late", "V-open", "V-part", "V-pend"]  # newest created first, Zoho's default
    assert numbers(status="overdue") == ["V-late"]
    assert numbers(status="open") == ["V-open"]
    assert numbers(status="unpaid") == ["V-late", "V-open", "V-part"]
    assert numbers(sort="transaction_posting_date")[0] == "V-open"
    assert len(numbers(sort="-vendor_name")) == 4
    assert client.get("/v1/purchases/bills", params={"sort": "raw"}).status_code == 400
    b = client.get("/v1/purchases/bills", params={"q": "V-late"}).json()["items"][0]
    assert b["transaction_posting_date"] == "2026-12-22" and b["date"] == "2026-11-27"
    assert b["has_attachment"] is True


def test_a_bill_shows_zohos_printed_totals_and_the_records_named_on_it(client, db, data):
    """Figures of real bill 106647-A: Zoho prints 3,765.55 and 259.84, Sub Total (Tax Inclusive) 4,025.39."""
    raw = {
        "vendor_name": "Sample Forwarder Inc.",
        "is_inclusive_tax": True, "sub_total": 3594.1, "tax_total": 431.29, "payment_made": 100,
        "taxes": [{"tax_name": "VAT (12%)", "tax_amount": 431.29}],
        "line_items": [
            {"line_item_id": "T1", "account_name": "Delivery expense", "item_total": 3362.1, "account_code": "7002-03",
             "line_item_taxes": [{"tax_amount": 403.45}]},
            {"line_item_id": "T2", "item_total": 232, "line_item_taxes": [{"tax_amount": 27.84}]},
        ],
        "payments": [{"payment_id": "P9", "payment_number": "1167242", "date": "2027-01-02", "amount": 100,
                      "payment_mode": "Check"}],
        "purchaseorders": [{"purchaseorder_id": "PO9", "purchaseorder_number": "PO-1226-01873"}],
    }  # fmt: skip
    b = Bill(zoho_org_id=ORG, zoho_id="T", bill_number="T-1", status="open", balance=Decimal("1"), raw=raw)
    db.add(b)
    db.flush()
    for i, z in enumerate(("T1", "T2")):
        db.add(LineItem(parent_type="bill", parent_id=b.id, zoho_line_item_id=z, name="x", item_order=i))
    db.commit()
    body = client.get(f"/v1/purchases/bills/{b.id}").json()
    assert Decimal(body["record"]["sub_total_shown"]) == Decimal("4025.39")
    assert [Decimal(x["amount_with_tax"]) for x in body["lines"]] == [Decimal("3765.55"), Decimal("259.84")]
    assert body["lines"][0]["account_code"] == "7002-03"
    assert body["record"]["taxes"] == [{"name": "VAT (12%)", "amount": 431.29}]
    assert body["payments"][0]["id"] is None and body["payments"][0]["number"] == "1167242"
    assert body["purchase_orders"][0]["number"] == "PO-1226-01873"
    # its vendor and account are not imported: the names on the bill itself are shown
    assert body["vendor"] == {"id": None, "name": "Sample Forwarder Inc.", "email": None}
    assert body["lines"][0]["account_name"] == "Delivery expense"
    found = client.get("/v1/purchases/bills", params={"q": "sample forw"}).json()["items"]
    assert [x["vendor_name"] for x in found] == ["Sample Forwarder Inc."]
