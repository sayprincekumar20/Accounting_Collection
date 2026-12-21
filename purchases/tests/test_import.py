"""Initial import of reference data and vendors against a fake Zoho Books: resumable, idempotent, newer-wins, masked."""

import json

import httpx
import pytest
from sqlalchemy import select, text

from app.config import Settings
from app.models import (
    Account,
    Item,
    SyncRun,
    SyncState,
    Vendor,
    VendorAddress,
    VendorBankAccount,
    VendorContact,
)
from app.sync.importer import import_module
from app.zoho_books import ZohoBooksClient
from app.zoho_gate import ZohoBudgetExhausted

ORG = "826683343"


class Gate:
    def __init__(self, allow=10_000):
        self.allow, self.used = allow, 0

    def wait(self, priority="essential"):
        if self.used >= self.allow:
            raise ZohoBudgetExhausted("routine Zoho calls paused")
        self.used += 1

    def sleep(self, s):
        pass


class FakeZoho:
    """Two pages of vendors with details, one page of accounts, items; records reads and refuses anything but GET."""

    def __init__(self):
        self.vendors = {
            "V1": {"contact_id": "V1", "contact_name": "Acme Supply", "status": "active", "outstanding_payable_amount": 1500.5,
                   "last_modified_time": "2026-12-01T09:00:00+0800"},
            "V2": {"contact_id": "V2", "contact_name": "Bravo Foods", "status": "inactive",
                   "last_modified_time": "2026-12-02T09:00:00+0800"},
            "V3": {"contact_id": "V3", "contact_name": "Charlie Ice", "status": "active",
                   "last_modified_time": "2026-12-03T09:00:00+0800"},
        }  # fmt: skip
        self.per_page = 2
        self.seen: list[str] = []
        self.fail_on: str | None = None

    def detail(self, vid):
        v = self.vendors[vid]
        return {
            **v,
            "tax_reg_no": "123-456-789-000",
            "contact_persons": [{"contact_person_id": f"{vid}P", "first_name": "Ana", "email": "ana@example.com",
                                 "is_primary_contact": True}],
            "billing_address": {"address": "1 Main St", "city": "Pasig", "country": "Philippines"},
            "shipping_address": {},
            "bank_accounts": [{"account_id": f"{vid}B", "bank_name": "BDO", "account_number": "001234567890",
                               "routing_number": "010530667"}],
        }  # fmt: skip

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET" or req.url.path.endswith("/oauth/v2/token")
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        path = req.url.path.removeprefix("/books/v3/")
        self.seen.append(path)
        if self.fail_on and self.fail_on in path:
            return httpx.Response(500)
        if path == "contacts":
            assert req.url.params["contact_type"] == "vendor"
            page = int(req.url.params["page"])
            ids = sorted(self.vendors)[(page - 1) * self.per_page : page * self.per_page]
            more = page * self.per_page < len(self.vendors)
            return ok({"contacts": [self.vendors[i] for i in ids], "page_context": {"has_more_page": more}})
        if path.startswith("contacts/"):
            return ok({"contact": self.detail(path.split("/")[1])})
        if path == "chartofaccounts":
            return ok({"chartofaccounts": [{"account_id": "A1", "account_name": "Cost of Goods Sold",
                                            "account_type": "cost_of_goods_sold", "is_active": True}]})  # fmt: skip
        if path == "items":
            return ok({"items": [{"item_id": "I1", "name": "Frozen Salmon", "purchase_rate": "450.00",
                                  "purchase_account_id": "A1", "status": "active"}]})  # fmt: skip
        if path == "settings/paymentterms":
            return ok({"data": {"payment_terms": [
                {"payment_terms_id": "T1", "payment_terms_label": "Net 30", "payment_terms": 30, "is_default": True},
                {"payment_terms_label": "Due on Receipt", "payment_terms": 0},
            ]}})  # fmt: skip
        return ok({})


def ok(body):
    return httpx.Response(200, json={"code": 0, **body})


@pytest.fixture()
def zoho():
    return FakeZoho()


def client(zoho, gate=None):
    ZohoBooksClient._token.clear()
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-import")
    return ZohoBooksClient(s, gate or Gate(), httpx.Client(transport=httpx.MockTransport(zoho.handler)))


def run(db, zoho, module, **kw):
    return import_module(db, client(zoho, kw.pop("gate", None)), module, ORG, "test", **kw)


def test_vendors_import_with_their_contacts_addresses_and_bank_accounts(db, zoho):
    r = run(db, zoho, "vendors")
    assert r["status"] == "done" and r["created"] == 3 and r["records_total"] == 3
    v = db.scalar(select(Vendor).where(Vendor.zoho_id == "V1"))
    assert v.contact_name == "Acme Supply" and str(v.outstanding_payable_amount) == "1500.50"
    assert v.tax_reg_no == "123-456-789-000" and v.status == "active"
    assert db.scalar(select(VendorContact).where(VendorContact.vendor_id == v.id)).first_name == "Ana"
    assert db.scalar(select(VendorAddress).where(VendorAddress.vendor_id == v.id)).city == "Pasig"
    st = db.get(SyncState, "vendors")
    assert st.import_status == "done" and st.import_cursor == {} and st.last_modified_seen.day == 3


def test_full_bank_numbers_are_never_stored_anywhere(db, zoho):
    run(db, zoho, "vendors")
    bank = db.scalars(select(VendorBankAccount)).first()
    assert bank.account_number_last4 == "7890" and bank.ifsc_or_routing == "****0667"
    dump = json.dumps(
        [r[0] for r in db.execute(text("select row_to_json(t)::text from (select * from pur_vendors) t"))]
        + [r[0] for r in db.execute(text("select row_to_json(t)::text from (select * from pur_vendor_bank_accounts) t"))]
    )  # fmt: skip
    assert "001234567890" not in dump and "010530667" not in dump
    assert "****7890" in dump


def test_running_it_again_changes_nothing_and_creates_no_duplicates(db, zoho):
    run(db, zoho, "vendors")
    r = run(db, zoho, "vendors")
    assert r["created"] == 0 and r["unchanged"] == 3
    assert db.scalar(text("select count(*) from pur_vendors")) == 3
    assert db.scalar(text("select count(*) from pur_vendor_contacts")) == 3


def test_a_newer_zoho_change_updates_and_an_older_copy_never_overwrites(db, zoho):
    run(db, zoho, "vendors")
    zoho.vendors["V1"] = {
        **zoho.vendors["V1"],
        "contact_name": "Acme Supply Inc",
        "last_modified_time": "2026-12-10T09:00:00+0800",
    }
    assert run(db, zoho, "vendors")["updated"] == 1
    zoho.vendors["V1"] = {
        **zoho.vendors["V1"],
        "contact_name": "OLD NAME",
        "last_modified_time": "2026-11-01T09:00:00+0800",
    }
    run(db, zoho, "vendors")
    db.expire_all()
    assert db.scalar(select(Vendor.contact_name).where(Vendor.zoho_id == "V1")) == "Acme Supply Inc"


def test_an_interrupted_import_resumes_from_the_saved_page(db, zoho):
    zoho.fail_on = "contacts/V3"  # page 2's detail fails
    r = run(db, zoho, "vendors")
    assert r["status"] == "failed" and r["pages"] == 1
    assert db.get(SyncState, "vendors").import_cursor == {"page": 2}
    assert db.scalar(text("select count(*) from pur_vendors")) == 2  # page 1 kept, page 2 rolled back
    zoho.fail_on, zoho.seen = None, []
    r = run(db, zoho, "vendors")
    assert r["status"] == "done" and r["created"] == 1
    assert "contacts/V1" not in zoho.seen  # page 1 was not read again


def test_a_used_up_budget_pauses_the_import_instead_of_failing(db, zoho):
    r = run(db, zoho, "vendors", gate=Gate(allow=4))  # token + list + 2 details, then refused
    assert r["status"] == "paused"
    assert db.get(SyncState, "vendors").import_status == "paused"


def test_max_pages_stops_after_a_small_first_try(db, zoho):
    r = run(db, zoho, "vendors", max_pages=1)
    assert r["status"] == "paused" and r["created"] == 2
    assert run(db, zoho, "vendors")["created"] == 1


def test_items_are_linked_to_their_purchase_account(db, zoho):
    run(db, zoho, "accounts")
    run(db, zoho, "items")
    acc = db.scalar(select(Account).where(Account.zoho_id == "A1"))
    item = db.scalar(select(Item).where(Item.zoho_id == "I1"))
    assert (
        acc.status == "active"
        and item.purchase_account_id == acc.id
        and str(item.purchase_rate) == "450.000000"
    )


def test_every_import_is_recorded_as_a_run_and_in_the_audit_log(db, zoho):
    run(db, zoho, "accounts")
    r = db.scalars(select(SyncRun)).one()
    assert r.kind == "import" and r.status == "done" and r.created == 1 and r.calls_used == 2
    assert db.scalar(text("select count(*) from pur_audit_log where action = 'purchases.import'")) == 1


def test_only_reads_are_sent_to_zoho(db, zoho):
    run(db, zoho, "vendors")  # FakeZoho asserts GET on every request
    assert zoho.seen[0] == "contacts"


def test_a_gate_failure_marks_the_import_failed_not_running(db, zoho):
    from sqlalchemy.exc import OperationalError

    class DownGate(Gate):
        def wait(self, priority="essential"):
            raise OperationalError("connect", {}, Exception("password authentication failed"))

    r = run(db, zoho, "vendors", gate=DownGate())
    assert r["status"] == "failed" and "gate unavailable" in r["errors"][0]["error"]
    assert db.get(SyncState, "vendors").import_status == "failed"
    assert db.scalars(select(SyncRun)).one().status == "failed"


def test_payment_terms_are_read_from_data_payment_terms_even_without_an_id(db, zoho):
    from app.models import PaymentTerm

    r = run(db, zoho, "payment_terms")
    assert r["status"] == "done" and r["created"] == 2
    terms = {t.payment_terms_label: t for t in db.scalars(select(PaymentTerm))}
    assert (
        terms["Net 30"].payment_terms == 30 and terms["Net 30"].is_default and terms["Net 30"].zoho_id == "T1"
    )
    assert terms["Due on Receipt"].zoho_id == "Due on Receipt:0"
    assert run(db, zoho, "payment_terms")["created"] == 0  # running again adds nothing
    assert db.scalar(text("select count(*) from pur_payment_terms")) == 2


def test_a_full_page_is_followed_even_when_zoho_says_there_are_no_more(db):
    """chartofaccounts answered has_more_page=false on a full page 2 while page 3 had 55 accounts."""
    sizes = {1: 200, 2: 200, 3: 55}

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        p = int(req.url.params["page"])
        rows = [{"account_id": f"A{p}-{i}", "account_name": f"Acc {p}-{i}"} for i in range(sizes.get(p, 0))]
        return ok({"chartofaccounts": rows, "page_context": {"has_more_page": False}})

    ZohoBooksClient._token.clear()
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-pages")
    c = ZohoBooksClient(s, Gate(), httpx.Client(transport=httpx.MockTransport(handler)))
    r = import_module(db, c, "accounts", ORG, "test")
    assert r["status"] == "done" and r["created"] == 455 and r["pages"] == 3


def test_remap_links_items_to_accounts_that_arrived_later_without_calling_zoho(db, zoho):
    run(db, zoho, "items")  # account A1 not imported yet: no link
    assert db.scalar(select(Item.purchase_account_id)) is None
    run(db, zoho, "accounts")
    zoho.seen = []
    from app.sync.remap import remap_module

    r = remap_module(db, "items", ORG, "test")
    assert r == {"module": "items", "rows": 1, "changed": 1, "zoho_calls": 0}
    assert zoho.seen == []
    db.expire_all()
    assert db.scalar(select(Item.purchase_account_id)) == db.scalar(select(Account.id))
    assert remap_module(db, "items", ORG, "test")["changed"] == 0


def test_the_tin_comes_from_the_tin_custom_field_when_zohos_own_field_is_empty():
    from app.sync.reference import Ctx, vendor_fields

    ctx = Ctx(session=None, org=ORG, now=None)
    assert (
        vendor_fields({"contact_name": "A", "tax_reg_no": "", "cf_tin": "111-222-333-000"}, ctx)["tax_reg_no"]
        == "111-222-333-000"
    )
    r = {"contact_name": "B", "tax_reg_no": "", "custom_fields": [{"label": "TIN", "value": "444-555"}]}
    assert vendor_fields(r, ctx)["tax_reg_no"] == "444-555"
    assert vendor_fields({"contact_name": "C", "tax_reg_no": "999"}, ctx)["tax_reg_no"] == "999"
