"""Zoho Books Workflow Rule webhooks: checked, queued (duplicates refused), then turned into ONE fresh read per record."""

import base64
import datetime as dt
import hashlib
import hmac
import json

import httpx
import pytest
from sqlalchemy import select, text

from app.config import Settings, get_settings
from app.models import Bill, Event, PaymentBill, VendorPayment
from app.sync.events import process_due
from app.zoho_books import ZohoBooksClient

ORG = "826683343"
URL = "/v1/purchases/webhooks/zoho-books"
HDR = {"x-purchases-webhook-token": "s3cretToken123"}


@pytest.fixture()
def hook(client, monkeypatch):
    monkeypatch.setenv("ZOHO_WEBHOOK_SECRETS", "oldSecret12345,s3cretToken123")
    get_settings.cache_clear()
    from app.api import webhooks

    webhooks.LIMIT.stamps.clear()
    yield client
    get_settings.cache_clear()


def body(module="bills", zid="B1", modified="2026-12-21T10:00:00+0800"):
    return {"module": module, "id": zid, "modified": modified}


def test_a_valid_webhook_is_queued_and_answered_at_once(hook, db):
    r = hook.post(URL, json=body(), headers=HDR)
    assert r.status_code == 200 and r.json() == {"accepted": True, "duplicate": False}
    e = db.scalar(select(Event))
    assert (e.module, e.zoho_id, e.status) == ("bills", "B1", "received")


def test_no_service_key_is_needed_but_a_wrong_or_missing_token_is_refused(hook, db):
    no_key = {"X-API-Key": ""}
    assert hook.post(URL, json=body(), headers=no_key).status_code == 401
    assert (
        hook.post(URL, json=body(), headers={**no_key, "x-purchases-webhook-token": "wrong"}).status_code
        == 401
    )
    assert hook.post(URL, json=body(), headers={**no_key, **HDR}).status_code == 200
    assert db.scalar(text("select count(*) from pur_events")) == 1


def test_both_secrets_work_during_a_change(hook):
    assert (
        hook.post(
            URL, json=body(zid="B7"), headers={"x-purchases-webhook-token": "oldSecret12345"}
        ).status_code
        == 200
    )


def test_zohos_hmac_signature_is_accepted_instead_of_the_token(hook, db):
    payload = body(zid="B9")
    flat = "".join(f"{k}{v}" for k, v in sorted(payload.items()))
    sig = base64.b64encode(hmac.new(b"s3cretToken123", flat.encode(), hashlib.sha256).digest()).decode()
    raw = json.dumps(payload)
    r = hook.post(
        URL, content=raw, headers={"content-type": "application/json", "x-zoho-webhook-signature": sig}
    )
    assert r.status_code == 200
    bad = hook.post(
        URL, content=raw, headers={"content-type": "application/json", "x-zoho-webhook-signature": "x"}
    )
    assert bad.status_code == 401


def test_form_encoded_bodies_work_too(hook, db):
    r = hook.post(
        URL,
        content="module=vendors&id=V1&modified=x",
        headers={**HDR, "content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 200 and db.scalar(select(Event.module)) == "vendors"


def test_the_same_event_twice_is_stored_once(hook, db):
    assert hook.post(URL, json=body(), headers=HDR).json()["duplicate"] is False
    assert hook.post(URL, json=body(), headers=HDR).json()["duplicate"] is True
    assert db.scalar(text("select count(*) from pur_events")) == 1


def test_unknown_modules_and_bad_ids_are_refused(hook, db):
    assert hook.post(URL, json=body(module="invoices"), headers=HDR).status_code == 422
    assert hook.post(URL, json=body(zid="1; drop table"), headers=HDR).status_code == 422
    assert db.scalar(text("select count(*) from pur_events")) == 0


def test_without_configured_secrets_every_webhook_is_refused(client, monkeypatch):
    monkeypatch.setenv("ZOHO_WEBHOOK_SECRETS", "")
    get_settings.cache_clear()
    assert client.post(URL, json=body(), headers=HDR).status_code == 503


# Processing the queue


class Gate:
    def wait(self, priority="essential"):
        self.last = priority

    def sleep(self, s):
        pass


class Zoho:
    def __init__(self):
        self.seen: list[str] = []
        self.fail = False
        self.bills = {
            "B1": {"bill_id": "B1", "bill_number": "BILL-1", "status": "partially_paid", "total": 224, "balance": 24,
                   "last_modified_time": "2026-12-21T10:00:00+0800", "line_items": []},
            "B2": {"bill_id": "B2", "bill_number": "BILL-2", "status": "paid", "total": 100, "balance": 0,
                   "last_modified_time": "2026-12-21T10:00:00+0800", "line_items": []},
        }  # fmt: skip

    def handler(self, req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        path = req.url.path.removeprefix("/books/v3/")
        self.seen.append(path)
        if self.fail:
            return httpx.Response(500)
        if path.startswith("bills/"):
            zid = path.split("/")[1]
            if zid not in self.bills:
                return httpx.Response(404)
            return httpx.Response(200, json={"code": 0, "bill": self.bills[zid]})
        if path == "vendorpayments/P1":
            return httpx.Response(200, json={"code": 0, "vendorpayment": {
                "payment_id": "P1", "payment_number": "PM-1", "amount": 300, "date": "2026-12-21",
                "last_modified_time": "2026-12-21T10:05:00+0800",
                "bills": [{"bill_id": "B1", "amount_applied": 200}, {"bill_id": "B2", "amount_applied": 100}]}})  # fmt: skip
        return httpx.Response(200, json={"code": 0})


@pytest.fixture()
def zoho():
    return Zoho()


def zclient(z, gate=None):
    ZohoBooksClient._token.clear()
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-events")
    return ZohoBooksClient(s, gate or Gate(), httpx.Client(transport=httpx.MockTransport(z.handler)))


def later(minutes=2):
    return dt.datetime.now(dt.UTC) + dt.timedelta(minutes=minutes)


def queue(db, module, zid, modified):
    from app.sync.events import enqueue

    enqueue(db, module, zid, modified)
    db.commit()


def test_events_wait_for_the_settle_window(db, zoho):
    queue(db, "bills", "B1", "a")
    assert process_due(db, zclient(zoho), ORG)["events"] == 0  # too fresh
    assert process_due(db, zclient(zoho), ORG, now=later())["done"] == 1


def test_several_events_for_one_record_become_one_read(db, zoho):
    for m in ("a", "b", "c"):
        queue(db, "bills", "B1", m)
    r = process_due(db, zclient(zoho), ORG, now=later())
    assert r == {"events": 3, "records": 1, "done": 3, "retry": 0, "failed": 0, "bills_queued": 0,
                 "from_webhook": 0, "from_zoho": 1}  # fmt: skip
    assert zoho.seen == ["bills/B1"]
    assert db.scalar(select(Bill.bill_number)) == "BILL-1"


def test_reads_for_webhooks_are_essential_priority(db, zoho):
    gate = Gate()
    queue(db, "bills", "B1", "a")
    process_due(db, zclient(zoho, gate), ORG, now=later())
    assert gate.last == "essential"


def test_a_payment_queues_a_fresh_read_of_every_bill_it_touches(db, zoho):
    queue(db, "vendor_payments", "P1", "x")
    r = process_due(db, zclient(zoho), ORG, now=later())
    assert r["bills_queued"] == 2
    assert db.scalar(select(VendorPayment.payment_number)) == "PM-1"
    r = process_due(db, zclient(zoho), ORG, now=later(5))
    assert r["done"] == 2 and sorted(zoho.seen[-2:]) == ["bills/B1", "bills/B2"]
    # a second run links the payment to the bills now present
    from app.sync.remap import remap_module

    remap_module(db, "vendor_payments", ORG, "test")
    assert db.scalar(text("select count(*) from pur_payment_bills where bill_id is not null")) == 2
    assert db.scalar(select(PaymentBill.amount_applied).order_by(PaymentBill.id)) is not None


def test_a_record_deleted_in_zoho_is_marked_not_erased(db, zoho):
    queue(db, "bills", "B1", "a")
    process_due(db, zclient(zoho), ORG, now=later())
    del zoho.bills["B1"]
    queue(db, "bills", "B1", "deleted")
    process_due(db, zclient(zoho), ORG, now=later())
    db.expire_all()
    b = db.scalar(select(Bill))
    assert b is not None and b.deleted_in_zoho is True


def test_errors_are_retried_with_backoff_and_then_marked_failed(db, zoho):
    zoho.fail = True
    queue(db, "bills", "B1", "a")
    t = later()
    for _ in range(6):
        process_due(db, zclient(zoho), ORG, now=t)
        e = db.scalar(select(Event))
        db.refresh(e)
        t = e.next_attempt_at + dt.timedelta(seconds=1)
    assert e.status == "failed" and e.attempts == 6 and "500" in e.error


def test_a_used_up_budget_waits_an_hour_without_counting_an_attempt(db, zoho):
    from app.zoho_gate import ZohoBudgetExhausted

    class Spent(Gate):
        def wait(self, priority="essential"):
            raise ZohoBudgetExhausted("used up")

    queue(db, "bills", "B1", "a")
    now = later()
    process_due(db, zclient(zoho, Spent()), ORG, now=now)
    e = db.scalar(select(Event))
    db.refresh(e)
    assert e.status == "received" and e.attempts == 0 and e.next_attempt_at >= now + dt.timedelta(minutes=59)


def test_zohos_default_payload_works_with_the_module_in_the_url(hook, db):
    whole = {"bill": {"bill_id": "B55", "bill_number": "BILL-55", "last_modified_time": "2026-12-21T11:00:00+0800",
                      "total": 999}}  # fmt: skip
    r = hook.post(URL + "?module=bills", json=whole, headers=HDR)
    assert r.status_code == 200
    e = db.scalar(select(Event))
    assert (e.module, e.zoho_id, e.zoho_modified) == ("bills", "B55", "2026-12-21T11:00:00+0800")
    assert "total" not in json.dumps(
        e.payload
    )  # no lines: not the whole record, so it is read from Zoho instead


def test_a_default_payload_under_another_key_is_still_understood(hook, db):
    r = hook.post(
        URL + "?module=vendor_payments",
        json={"vendor_payment": {"payment_id": "P9", "last_modified_time": "t"}},
        headers=HDR,
    )
    assert r.status_code == 200 and db.scalar(select(Event.zoho_id)) == "P9"


def whole_bill(zid="B77", modified="2026-12-22T10:12:41+0800", lines=2, total=3953.51):
    """Shaped like a real Default Payload from Rare Global Food's Zoho Books (22 Dec 2026), shortened."""
    return {"bill": {
        "bill_id": zid, "bill_number": "106647-A", "vendor_id": "V1", "vendor_name": "Redgold Forwarder Inc.",
        "date": "2026-11-20", "due_date": "2026-12-20", "status": "overdue", "total": total, "balance": total,
        "branch_name": "Rare Global Food Trading Corp.", "last_modified_time": modified,
        "line_items": [{"line_item_id": f"L{i}", "account_id": "A1", "description": "Freight " + "x" * 3000,
                        "quantity": 1, "rate": 100, "item_total": 100} for i in range(lines)],
    }}  # fmt: skip


def test_a_whole_record_from_zoho_is_saved_without_any_zoho_call(hook, db, zoho):
    assert hook.post(URL + "?module=bills", json=whole_bill(), headers=HDR).status_code == 200
    e = db.scalar(select(Event))
    assert e.payload["record"]["bill_number"] == "106647-A"
    r = process_due(db, zclient(zoho), ORG, now=later())
    assert r["from_webhook"] == 1 and r["from_zoho"] == 0
    assert zoho.seen == []  # no Zoho call at all
    b = db.scalar(select(Bill).where(Bill.zoho_id == "B77"))
    assert b.bill_number == "106647-A" and b.status == "overdue" and str(b.total) == "3953.51"
    assert db.scalar(text("select count(*) from pur_line_items")) == 2
    db.refresh(e)
    assert e.status == "done" and "record" not in e.payload and e.payload["source"] == "webhook"


def test_of_several_whole_records_the_newest_is_saved(hook, db, zoho):
    hook.post(
        URL + "?module=bills", json=whole_bill(modified="2026-12-22T10:20:00+0800", total=50), headers=HDR
    )
    hook.post(
        URL + "?module=bills", json=whole_bill(modified="2026-12-22T10:10:00+0800", total=10), headers=HDR
    )
    process_due(db, zclient(zoho), ORG, now=later())
    assert str(db.scalar(select(Bill.total))) == "50.00"


def test_a_bill_with_many_lines_is_accepted(hook, db):
    big = whole_bill(lines=150)  # about 500 KB
    assert len(json.dumps(big)) > 400_000
    assert hook.post(URL + "?module=bills", json=big, headers=HDR).status_code == 200


def test_bank_numbers_in_a_webhook_are_masked_before_they_are_stored(hook, db):
    vendor = {"contact": {"contact_id": "V5", "contact_name": "Acme", "last_modified_time": "2026-12-22T10:00:00+0800",
                          "contact_persons": [],
                          "bank_accounts": [{"account_number": "001234567890", "routing_number": "010530667"}]}}  # fmt: skip
    assert hook.post(URL + "?module=vendors", json=vendor, headers=HDR).status_code == 200
    stored = json.dumps(db.scalar(select(Event.payload)))
    assert "001234567890" not in stored and "010530667" not in stored and "7890" in stored


def test_zohos_check_when_a_webhook_is_saved_is_answered_ok_and_stores_nothing(hook, db):
    for headers in (HDR, {}):  # with or without the token
        for sample in ({}, {"contact": {"contact_name": "Sample"}}):
            r = hook.post(URL + "?module=vendors", json=sample, headers=headers)
            assert r.status_code == 200 and r.json() == {"accepted": False, "test": True}
    assert db.scalar(text("select count(*) from pur_events")) == 0


def test_a_real_record_without_the_token_is_still_refused(hook, db):
    r = hook.post(URL + "?module=vendors", json={"contact": {"contact_id": "V5"}}, headers={})
    assert r.status_code == 401
