"""Import of the purchase documents against a fake Zoho Books: lines, links between documents, allocations."""

import httpx
import pytest
from sqlalchemy import select, text

from app.config import Settings
from app.models import (
    Bill,
    BillPurchaseOrder,
    CreditBill,
    Expense,
    LineItem,
    PaymentBill,
    PurchaseOrder,
    RecurringBill,
    RecurringExpense,
    Vendor,
    VendorCredit,
    VendorPayment,
)
from app.sync.importer import import_module
from app.zoho_books import ZohoBooksClient

ORG = "826683343"
T = "2026-12-10T09:00:00+0800"


def line(i, item="I1", amount=100):
    return {"line_item_id": f"L{i}", "item_id": item, "account_id": "A1", "name": f"Line {i}", "quantity": 2,
            "rate": amount / 2, "tax_id": "TX1", "tax_percentage": 12, "item_total": amount}  # fmt: skip


DOCS = {
    "purchaseorders": ("purchaseorder", "purchaseorder_id", [
        {"purchaseorder_id": "PO1", "purchaseorder_number": "PO-0001", "vendor_id": "V1", "date": "2026-12-01",
         "status": "billed", "billed_status": "billed", "total": 224, "last_modified_time": T,
         "line_items": [line(1, amount=200)]},
    ]),
    "purchasereceives": ("purchasereceive", "receive_id", [
        {"receive_id": "R1", "receive_number": "PR-00016", "purchaseorder_id": "PO1", "purchaseorder_number": "PO-0001",
         "vendor_id": "V1", "date": "2026-12-03", "status": "received", "billed_status": "billed",
         "last_modified_time": T, "line_items": [{**line(9, amount=0), "quantity": 358.1}]},
    ]),
    "bills": ("bill", "bill_id", [
        {"bill_id": "B2", "bill_number": "BILL-2", "vendor_id": "V1", "date": "2026-12-05", "due_date": "2027-01-04",
         "status": "open", "total": 500, "balance": 500, "last_modified_time": T, "line_items": [line(2, amount=500)]},
        {"bill_id": "B1", "bill_number": "BILL-1", "vendor_id": "V1", "date": "2026-12-02", "due_date": "2027-01-01",
         "status": "partially_paid", "total": 224, "balance": 24, "last_modified_time": T,
         "purchaseorder_ids": ["PO1"], "line_items": [line(3, amount=200)]},
        {"bill_id": "B0", "bill_number": "BILL-0", "vendor_id": "V1", "date": "2025-06-01", "status": "paid",
         "total": 50, "balance": 0, "last_modified_time": T, "line_items": []},
    ]),
    "vendorpayments": ("vendorpayment", "payment_id", [
        {"payment_id": "P1", "payment_number": "PM-1", "vendor_id": "V1", "date": "2026-12-06", "amount": 200,
         "payment_mode": "Bank Transfer", "paid_through_account_id": "A2", "last_modified_time": T,
         "bills": [{"bill_payment_id": "BP1", "bill_id": "B1", "amount_applied": 200}]},
    ]),
    "vendorcredits": ("vendor_credit", "vendor_credit_id", [
        {"vendor_credit_id": "C1", "vendor_credit_number": "VC-1", "vendor_id": "V1", "date": "2026-12-07",
         "status": "closed", "total": 20, "balance": 0, "last_modified_time": T, "line_items": [line(4, amount=20)],
         "bills_credited": [{"vendor_credit_bill_id": "CB1", "bill_id": "B1", "amount": 20, "date": "2026-12-07"}]},
    ]),
    "expenses": ("expense", "expense_id", [
        {"expense_id": "E1", "date": "2026-12-08", "account_id": "A1", "paid_through_account_id": "A2",
         "vendor_id": "V1", "amount": 1500, "total": 1500, "is_billable": False, "status": "unbilled",
         "last_modified_time": T},
    ]),
    "recurringexpenses": ("recurring_expense", "recurring_expense_id", [
        {"recurring_expense_id": "RE1", "recurrence_name": "Office rent", "repeat_every": 1,
         "recurrence_frequency": "months", "start_date": "2026-01-01", "next_expense_date": "2027-01-01",
         "account_id": "A1", "amount": 30000, "status": "active", "last_modified_time": T},
    ]),
    "recurringbills": ("recurring_bill", "recurring_bill_id", [
        {"recurring_bill_id": "RB1", "recurrence_name": "Cold storage", "repeat_every": 1,
         "recurrence_frequency": "months", "next_bill_date": "2027-01-05", "vendor_id": "V1", "total": 8000,
         "status": "active", "last_modified_time": T, "line_items": [line(5, amount=8000)]},
    ]),
}  # fmt: skip
LIST_KEY = {"vendorcredits": "vendor_credits", "recurringexpenses": "recurring_expenses",
            "recurringbills": "recurring_bills"}  # fmt: skip


class FakeZoho:
    def __init__(self, per_page=200):
        self.seen: list[str] = []
        self.per_page = per_page

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET" or req.url.path.endswith("/oauth/v2/token")
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        path = req.url.path.removeprefix("/books/v3/")
        self.seen.append(path)
        head, _, zid = path.partition("/")
        if head in DOCS:
            detail_key, id_field, docs = DOCS[head]
            if zid:
                found = next((d for d in docs if d[id_field] == zid), None)
                return ok({detail_key: found}) if found else httpx.Response(404)
            page = int(req.url.params.get("page", 1))
            if head in (
                "bills",
                "purchaseorders",
                "purchasereceives",
                "vendorpayments",
                "vendorcredits",
                "expenses",
            ):
                assert req.url.params["sort_column"] == "date" and req.url.params["sort_order"] == "D"
            rows = sorted(docs, key=lambda d: d.get("date", ""), reverse=True)
            chunk = rows[(page - 1) * self.per_page : page * self.per_page]
            listed = [
                {k: v for k, v in d.items() if k not in ("line_items", "bills", "bills_credited")}
                for d in chunk
            ]
            more = page * self.per_page < len(rows)
            return ok({LIST_KEY.get(head, head): listed, "page_context": {"has_more_page": more}})
        if path == "contacts":
            return ok({"contacts": [{"contact_id": "V1", "contact_name": "Acme", "last_modified_time": T}]})
        if path == "contacts/V1":
            return ok({"contact": {"contact_id": "V1", "contact_name": "Acme"}})
        if path == "chartofaccounts":
            return ok({"chartofaccounts": [{"account_id": "A1", "account_name": "COGS"},
                                           {"account_id": "A2", "account_name": "BDO"}]})  # fmt: skip
        if path == "items":
            return ok({"items": [{"item_id": "I1", "name": "Salmon"}]})
        if path == "settings/taxes":
            return ok({"taxes": [{"tax_id": "TX1", "tax_name": "VAT", "tax_percentage": 12}]})
        return ok({})


def ok(body):
    return httpx.Response(200, json={"code": 0, **body})


@pytest.fixture()
def zoho():
    return FakeZoho()


def client(zoho):
    ZohoBooksClient._token.clear()
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-docs")
    return ZohoBooksClient(s, Gate(), httpx.Client(transport=httpx.MockTransport(zoho.handler)))


class Gate:
    def wait(self, priority="essential"):
        pass

    def sleep(self, s):
        pass


def run(db, zoho, module, **kw):
    return import_module(db, client(zoho), module, ORG, "test", **kw)


def load_reference(db, zoho):
    for m in ("accounts", "taxes", "items", "vendors"):
        assert run(db, zoho, m)["status"] == "done"


def load_all(db, zoho):
    load_reference(db, zoho)
    for m in ("purchase_orders", "purchase_receives", "bills", "vendor_payments", "vendor_credits", "expenses", "recurring_expenses",
              "recurring_bills"):  # fmt: skip
        r = run(db, zoho, m)
        assert r["status"] == "done", r


def test_every_document_module_imports_with_its_fields(db, zoho):
    load_all(db, zoho)
    vendor = db.scalar(select(Vendor.id))
    po = db.scalar(select(PurchaseOrder))
    assert po.purchaseorder_number == "PO-0001" and po.vendor_id == vendor and str(po.total) == "224.00"
    b1 = db.scalar(select(Bill).where(Bill.bill_number == "BILL-1"))
    assert (
        b1.status == "partially_paid"
        and str(b1.balance) == "24.00"
        and b1.due_date.isoformat() == "2027-01-01"
    )
    pay = db.scalar(select(VendorPayment))
    assert pay.payment_mode == "Bank Transfer" and pay.paid_through_account_id is not None
    assert db.scalar(select(VendorCredit)).vendor_credit_number == "VC-1"
    assert str(db.scalar(select(Expense)).total) == "1500.00"
    assert db.scalar(select(RecurringExpense)).next_date.isoformat() == "2027-01-01"
    assert db.scalar(select(RecurringBill)).next_date.isoformat() == "2027-01-05"


def test_lines_are_stored_and_linked_to_items_accounts_and_taxes(db, zoho):
    load_all(db, zoho)
    b1 = db.scalar(select(Bill).where(Bill.bill_number == "BILL-1"))
    lines = db.scalars(
        select(LineItem).where(LineItem.parent_type == "bill", LineItem.parent_id == b1.id)
    ).all()
    assert len(lines) == 1
    li = lines[0]
    assert (
        li.item_id
        and li.account_id
        and li.tax_id
        and str(li.item_total) == "200.00"
        and str(li.quantity) == "2.000000"
    )
    assert (
        db.scalar(text("select count(*) from pur_line_items")) == 6
    )  # PO, receive, 2 bills, credit, recurring bill


def test_bills_link_to_their_purchase_order_and_payments_and_credits_to_their_bills(db, zoho):
    load_all(db, zoho)
    b1 = db.scalar(select(Bill.id).where(Bill.bill_number == "BILL-1"))
    po = db.scalar(select(PurchaseOrder.id))
    assert db.scalar(select(BillPurchaseOrder.purchaseorder_id).where(BillPurchaseOrder.bill_id == b1)) == po
    pb = db.scalar(select(PaymentBill))
    assert pb.bill_id == b1 and str(pb.amount_applied) == "200.00" and pb.zoho_bill_payment_id == "BP1"
    cb = db.scalar(select(CreditBill))
    assert cb.bill_id == b1 and str(cb.amount_applied) == "20.00"


def test_a_rerun_makes_no_detail_calls_for_unchanged_documents(db, zoho):
    load_all(db, zoho)
    zoho.seen = []
    r = run(db, zoho, "bills")
    assert r["unchanged"] == 3 and r["created"] == r["updated"] == 0
    assert zoho.seen == ["bills"]  # only the list: 1 call instead of 4
    assert db.scalar(text("select count(*) from pur_line_items where parent_type = 'bill'")) == 2


def test_a_changed_document_replaces_its_lines_instead_of_adding_to_them(db, zoho):
    load_all(db, zoho)
    _, _, bills = DOCS["bills"]
    b2 = next(b for b in bills if b["bill_id"] == "B2")
    saved = dict(b2)
    try:
        b2.update(
            last_modified_time="2026-12-20T09:00:00+0800",
            line_items=[line(6, amount=300), line(7, amount=200)],
        )
        assert run(db, zoho, "bills")["updated"] == 1
        bid = db.scalar(select(Bill.id).where(Bill.bill_number == "BILL-2"))
        names = db.scalars(
            select(LineItem.name).where(LineItem.parent_type == "bill", LineItem.parent_id == bid)
        ).all()
        assert sorted(names) == ["Line 6", "Line 7"]
    finally:
        b2.clear()
        b2.update(saved)


def test_since_stops_at_older_documents_and_a_later_run_continues_with_the_history(db):
    zoho = FakeZoho(per_page=1)
    load_reference(db, zoho)
    r = run(db, zoho, "bills", since=__import__("datetime").date(2026, 12, 3))
    assert r["status"] == "paused" and r["created"] == 2 and "older than 2026-12-03" in r["note"]
    r = run(db, zoho, "bills")
    assert r["status"] == "done" and r["created"] == 1  # the 2025 bill


def test_payments_imported_before_their_bills_are_linked_by_remap_without_zoho_calls(db, zoho):
    load_reference(db, zoho)
    run(db, zoho, "vendor_payments")  # bills not there yet
    assert db.scalar(select(PaymentBill.bill_id)) is None
    run(db, zoho, "purchase_orders")
    run(db, zoho, "bills")
    zoho.seen = []
    from app.sync.remap import remap_module

    remap_module(db, "vendor_payments", ORG, "test")
    assert zoho.seen == []
    assert db.scalar(select(PaymentBill.bill_id)) == db.scalar(
        select(Bill.id).where(Bill.bill_number == "BILL-1")
    )
    assert db.scalar(text("select count(*) from pur_payment_bills")) == 1


def test_purchase_receives_import_linked_to_their_po_with_the_quantity(db, zoho):
    from app.models import PurchaseReceive

    load_all(db, zoho)
    r = db.scalar(select(PurchaseReceive))
    assert r.purchasereceive_number == "PR-00016" and r.billed_status == "billed"
    assert r.purchaseorder_id == db.scalar(select(PurchaseOrder.id)) and str(r.quantity_total) == "358.100000"
