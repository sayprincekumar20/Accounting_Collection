"""Draft bills from the Finance Hub (Prince, 23 Dec 2026, step 1): drafts only, never twice, always audited."""

import ast
import datetime as dt
import json
import re
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.models import Account, AuditLog, Bill, BillWrite, Item, Setting, Tax, Vendor
from app.zoho_books import ZohoBooksClient
from app.zoho_gate import ZohoBudgetExhausted

APP = Path(__file__).resolve().parent.parent / "app"
ORG = "826683343"
MARIA = {"X-Acting-User": "Maria%20Santos", "X-Acting-Login": "maria"}


class Zoho:
    """Zoho Books with its bills in memory."""

    def __init__(self):
        self.bills: dict[str, dict] = {}
        self.sent: list[tuple[str, str]] = []
        self.bodies: list[dict] = []
        self.new_status = "draft"
        self.mode = (
            ""  # lose_answer (saved, no answer), lose_request (not saved, no answer), refuse, busy, forbid
        )
        self.drop: set[str] = set()  # fields Zoho quietly ignores
        self.clock = 0

    def stamp(self):
        self.clock += 1
        return f"2026-12-23T12:00:{self.clock:02d}+0800"

    def save(self, bid, body, status):
        old = self.bills.get(bid, {})
        lines = [
            {
                "line_item_id": li.get("line_item_id") or f"{bid}L{i}",
                "item_total": li["quantity"] * li["rate"],
                **li,
            }
            for i, li in enumerate(body["line_items"])
        ]
        new = {**old, **{k: v for k, v in body.items() if k not in self.drop}, "line_items": lines, "bill_id": bid,
               "status": status, "currency_code": "PHP", "total": sum(x["item_total"] for x in lines),
               "last_modified_time": self.stamp()}  # fmt: skip
        self.bills[bid] = new
        return new

    def handler(self, req):
        path = req.url.path
        if path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        self.sent.append((req.method, path.removeprefix("/books/v3/")))
        bid = path.split("/bills")[-1].strip("/")
        if req.method == "GET":
            if bid:
                b = self.bills.get(bid)
                return httpx.Response(200, json={"code": 0, "bill": b}) if b else httpx.Response(404)
            n = req.url.params["bill_number"]
            found = [b for b in self.bills.values() if b["bill_number"] == n]
            return httpx.Response(200, json={"code": 0, "bills": found})
        body = json.loads(req.content)
        self.bodies.append(body)
        if self.mode == "refuse":
            return httpx.Response(400, json={"code": 1, "message": "Please select an account"})
        if self.mode == "busy":
            return httpx.Response(429)
        if self.mode == "forbid":
            return httpx.Response(401, json={"code": 57, "message": "You are not authorized"})
        if self.mode == "lose_request":
            raise httpx.ReadTimeout("lost")
        new = self.save(bid or f"N{len(self.bills) + 1}", body, self.new_status if not bid else "draft")
        if self.mode == "lose_answer":
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"code": 0, "bill": new})

    def writes(self):
        return [x for x in self.sent if x[0] != "GET"]


class Gate:
    def __init__(self):
        self.calls, self.empty = [], False

    def wait(self, priority="essential"):
        if self.empty:
            raise ZohoBudgetExhausted("this service's Zoho budget for today (800 calls) is used up")
        self.calls.append(priority)

    def sleep(self, s):
        pass


@pytest.fixture()
def zoho():
    return Zoho()


@pytest.fixture()
def gate(monkeypatch):
    g = Gate()
    monkeypatch.setattr("app.gate.get_gate", lambda: g)
    return g


@pytest.fixture()
def hub(client, zoho, gate):
    """The API with saving turned on and the fake Zoho behind it."""
    from app.api.bills import get_http
    from app.config import Settings, get_settings

    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="read-key",
                 zoho_bills_refresh_token="bills-key", bill_writes_enabled=True, service_api_key="test-key")  # fmt: skip
    ZohoBooksClient._token.clear()
    client.app.dependency_overrides[get_settings] = lambda: s
    client.app.dependency_overrides[get_http] = lambda: httpx.Client(
        transport=httpx.MockTransport(zoho.handler)
    )
    client.headers.update(MARIA)
    client.settings = s
    return client


@pytest.fixture()
def ids(db):
    v = Vendor(
        zoho_org_id=ORG, zoho_id="V1", contact_name="Acme Supply", currency_code="PHP", status="active"
    )
    usd = Vendor(zoho_org_id=ORG, zoho_id="V2", contact_name="US Foods", currency_code="USD")
    a = Account(zoho_org_id=ORG, zoho_id="A1", account_name="Delivery expense", account_code="7002-03")
    t = Tax(zoho_org_id=ORG, zoho_id="T1", tax_name="VAT", tax_percentage=12)
    i = Item(zoho_org_id=ORG, zoho_id="I1", name="PORK HAM", unit="kg")
    db.add_all([v, usd, a, t, i])
    db.commit()
    return {"v": v.id, "usd": usd.id, "a": a.id, "t": t.id, "i": i.id}


def form(ids, n=1, **more):
    return {
        "request_id": f"request-000000000{n}", "vendor_id": ids["v"], "branch_id": "LOC1", "bill_number": "0255",
        "date": "2026-12-20", "posting_date": "2026-12-23", "due_date": "2027-01-19", "payment_terms": 30,
        "payment_terms_label": "Net 30", "is_inclusive_tax": True, "notes": "Freight",
        "custom_fields": {"1": True, "2": False},
        "lines": [{"account_id": ids["a"], "description": "Freight", "quantity": "1", "rate": "3765.55",
                   "tax_id": ids["t"], "tds_tax_id": "TDS2", "tags": {"TAG1": "OPT1"}}],
        **more,
    }  # fmt: skip


def draft(hub, ids, **more):
    r = hub.post("/v1/purchases/bills", json=form(ids, **more))
    assert r.status_code == 200, r.text
    return r.json()


def edit_form(hub, ids, bill_id, n=2, **more):
    f = hub.get(f"/v1/purchases/bills/{bill_id}/form").json()
    assert f["editable"], f["reason"]
    keep = ("branch_id", "bill_number", "reference_number", "date", "posting_date", "due_date", "payment_terms",
            "payment_terms_label", "is_inclusive_tax", "adjustment", "notes", "custom_fields", "expected_modified")  # fmt: skip
    lines = [{k: v for k, v in li.items() if k not in ("item_name", "unit")} for li in f["lines"]]
    return {**{k: f[k] for k in keep}, "vendor_id": f["vendor"]["id"], "lines": lines,
            "request_id": f"request-000000000{n}", **more}  # fmt: skip


def audits(db):
    db.expire_all()
    return list(db.scalars(select(AuditLog).where(AuditLog.action.like("bill.%")).order_by(AuditLog.id)))


# What this service is able to send at all


def test_only_create_and_update_a_bill_exist_and_nothing_else_can_change_zoho():
    src = (APP / "zoho_bill_writer.py").read_text()
    assert src.count("c.http.post(") == 1 and src.count("c.http.put(") == 1
    writers = set()
    for f in APP.rglob("*.py"):
        code = f.read_text()
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.Attribute) and node.attr in {"post", "put", "patch", "delete", "request"}:
                if isinstance(node.value, ast.Attribute) and node.value.attr == "http":
                    writers.add((f.name, node.attr))
        if f.name != "zoho_bill_writer.py":
            assert not re.search(r"BillWriter\([^)]*\)\.(?!create|update)", code)
        for word in ("/submit", "/approve", "status/open", "status/void", "/payments"):
            assert word not in code, f"{f.name} mentions {word}"
    assert writers == {
        ("zoho_books.py", "post"),
        ("zoho_bill_writer.py", "post"),
        ("zoho_bill_writer.py", "put"),
    }


def test_saving_is_off_until_it_is_turned_on(hub, zoho, ids):
    hub.settings.bill_writes_enabled = False
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 423 and "not turned on" in r.json()["detail"]
    assert zoho.sent == []
    assert hub.get("/v1/purchases/bills/saving").json()["enabled"] is False


def test_a_save_without_a_named_employee_is_refused(hub, zoho, ids):
    del hub.headers["X-Acting-User"]
    assert hub.post("/v1/purchases/bills", json=form(ids)).status_code == 400
    assert zoho.sent == []


# Create


def test_a_new_draft_is_saved_in_zoho_and_in_our_copy_with_the_employee_on_the_audit_line(
    hub, db, zoho, gate, ids
):
    out = draft(hub, ids)
    assert out["status"] == "draft" and out["not_kept"] == []
    assert zoho.sent == [("GET", "bills"), ("POST", "bills")]  # duplicate check, then the save
    assert (
        set(gate.calls) == {"essential"} and len(gate.calls) == 4
    )  # two sign-ins (two keys) and the two calls
    body = zoho.bodies[0]
    assert (
        body["bill_number"] == "0255" and body["vendor_id"] == "V1" and body["txn_value_date"] == "2026-12-23"
    )
    assert body["line_items"][0]["rate"] == 3765.55 and body["line_items"][0]["tds_tax_id"] == "TDS2"
    assert body["line_items"][0]["tags"] == [{"tag_id": "TAG1", "tag_option_id": "OPT1"}]
    assert not {"status", "approvers", "is_draft"} & set(body)
    b = db.scalar(select(Bill))
    assert (b.bill_number, b.status, b.vendor_id) == ("0255", "draft", ids["v"])
    a = audits(db)
    assert [x.action for x in a] == ["bill.create.saved"]
    assert a[0].actor == "Maria Santos" and a[0].detail["login"] == "maria" and a[0].at is not None
    assert {"field": "Bill#", "from": None, "to": "0255"} in a[0].detail["changes"]
    page = hub.get(f"/v1/purchases/bills/{b.id}").json()
    assert page["edit_reason"] is None and page["hub_history"][0]["by"] == "Maria Santos"


def test_pressing_save_twice_makes_one_bill(hub, zoho, ids):
    one, two = draft(hub, ids), draft(hub, ids)
    assert one["id"] == two["id"] and two["repeated"] is True
    assert len(zoho.writes()) == 1


def test_the_same_bill_number_of_the_same_vendor_is_stopped(hub, db, zoho, ids):
    zoho.save("OLD", {"vendor_id": "V1", "bill_number": "0255", "line_items": []}, "paid")  # only in Zoho
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 409 and r.json()["code"] == "duplicate" and zoho.writes() == []
    zoho.bills["OLD"]["bill_number"] = "255"  # another number: allowed
    draft(hub, ids)


def test_a_lost_answer_is_looked_up_in_zoho_and_not_sent_again(hub, db, zoho, ids):
    zoho.mode = "lose_answer"
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 504 and "not saved twice" in r.json()["detail"]
    zoho.mode = ""
    out = draft(hub, ids)
    assert out["status"] == "draft" and len(zoho.writes()) == 1 and len(zoho.bills) == 1
    assert [a.action for a in audits(db)] == ["bill.create.unclear", "bill.create.saved"]


def test_a_lost_request_is_sent_again_only_after_zoho_had_a_minute(hub, db, zoho, ids):
    zoho.mode = "lose_request"
    assert hub.post("/v1/purchases/bills", json=form(ids)).status_code == 504
    zoho.mode = ""
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 504 and "Wait a minute" in r.json()["detail"] and len(zoho.writes()) == 1
    db.execute(
        BillWrite.__table__.update().values(updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=2))
    )
    db.commit()
    draft(hub, ids)
    assert len(zoho.bills) == 1


def test_a_crash_after_sending_is_treated_as_a_lost_answer(hub, db, zoho, ids):
    draft(hub, ids)
    db.execute(BillWrite.__table__.update().values(state="sent"))  # died before writing down the answer
    db.execute(Bill.__table__.delete())
    db.commit()
    draft(hub, ids)
    assert len(zoho.writes()) == 1 and db.scalar(select(func.count()).select_from(Bill)) == 1


def test_a_bill_zoho_does_not_save_as_draft_locks_every_further_save(hub, db, zoho, ids):
    zoho.new_status = "open"
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 423 and "'open' instead of a draft" in r.json()["detail"]
    assert db.scalar(select(Bill.status)) == "open"  # our copy shows what Zoho has
    again = hub.post("/v1/purchases/bills", json=form(ids, 2, bill_number="0256"))
    assert again.status_code == 423 and len(zoho.writes()) == 1
    assert audits(db)[-1].action == "bill.create.not_draft"

    from app.tools.bill_writes import main

    assert main(["unlock", "--by", "Prince"]) == 0
    db.expire_all()
    assert db.get(Setting, "bill_writes").value == {"locked": None}
    assert audits(db)[-1].actor == "Prince"


@pytest.mark.parametrize("mode,code,words", [
    ("refuse", 422, "Please select an account"), ("busy", 503, "Try again"), ("forbid", 422, "bills.CREATE"),
])  # fmt: skip
def test_a_refusal_is_told_and_the_corrected_form_can_be_saved(hub, db, zoho, ids, mode, code, words):
    zoho.mode = mode
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == code and words in r.json()["detail"]
    assert db.scalar(select(func.count()).select_from(Bill)) == 0
    zoho.mode = ""
    draft(hub, ids, notes="corrected")
    assert len(zoho.bills) == 1


def test_without_zoho_budget_nothing_is_sent(hub, zoho, gate, ids):
    gate.empty = True
    r = hub.post("/v1/purchases/bills", json=form(ids))
    assert r.status_code == 503 and "budget" in r.json()["detail"] and zoho.sent == []


def test_what_zoho_did_not_keep_is_reported(hub, zoho, ids):
    zoho.drop = {"txn_value_date"}
    assert draft(hub, ids)["not_kept"] == ["Transaction Posting Date"]


@pytest.mark.parametrize("bad", [
    {"vendor_id": 9999}, {"bill_number": ""}, {"lines": []}, {"status": "open"}, {"approvers": []},
    {"request_id": "x"}, {"date": "soon"},
])  # fmt: skip
def test_bad_or_extra_fields_are_refused_before_zoho(hub, zoho, ids, bad):
    assert hub.post("/v1/purchases/bills", json={**form(ids), **bad}).status_code == 422
    assert zoho.sent == []


def test_a_foreign_currency_vendor_is_left_to_zoho(hub, zoho, ids):
    r = hub.post("/v1/purchases/bills", json=form(ids, vendor_id=ids["usd"]))
    assert r.status_code == 422 and "USD" in r.json()["detail"] and zoho.sent == []


# Edit


def test_a_draft_is_edited_and_the_changes_are_on_the_audit_line(hub, db, zoho, ids):
    b = draft(hub, ids)
    z = next(iter(zoho.bills.values()))
    z["line_items"][0]["customer_id"] = "C9"  # not on the form: must survive
    f = edit_form(hub, ids, b["id"], notes="Freight, corrected")
    f["lines"][0]["rate"] = "4000"
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 200, r.text
    assert zoho.sent[-2:] == [("GET", f"bills/{z['bill_id']}"), ("PUT", f"bills/{z['bill_id']}")]
    assert zoho.bodies[-1]["line_items"][0]["customer_id"] == "C9"
    last = audits(db)[-1]
    assert last.action == "bill.edit.saved" and last.actor == "Maria Santos"
    assert last.detail["changes"] == [
        {"field": "Notes", "from": "Freight", "to": "Freight, corrected"},
        {"field": "Line 1: Rate", "from": 3765.55, "to": 4000},
    ]
    again = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert again.json()["repeated"] is True and len(zoho.writes()) == 2


@pytest.mark.parametrize(
    "status", ["pending_approval", "open", "overdue", "partially_paid", "paid", "void", "approved"]
)
def test_only_drafts_can_be_edited_even_when_our_copy_is_behind(hub, db, zoho, ids, status):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"])
    next(iter(zoho.bills.values())).update(status=status, last_modified_time=zoho.stamp())  # moved on in Zoho
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 422 and "Only draft bills" in r.json()["detail"]
    assert len(zoho.writes()) == 1
    db.expire_all()
    assert db.get(Bill, b["id"]).status == status  # our copy caught up
    reads = len(zoho.sent)
    f["request_id"] = "request-0000000009"
    assert hub.put(f"/v1/purchases/bills/{b['id']}", json=f).status_code == 422
    assert len(zoho.sent) == reads  # known now: no Zoho call
    assert hub.get(f"/v1/purchases/bills/{b['id']}/form").json()["editable"] is False


def test_a_change_made_in_zoho_meanwhile_is_not_overwritten(hub, zoho, ids):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"])
    next(iter(zoho.bills.values())).update(notes="from Zoho", last_modified_time=zoho.stamp())
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 409 and r.json()["code"] == "conflict" and len(zoho.writes()) == 1
    assert hub.get(f"/v1/purchases/bills/{b['id']}/form").json()["notes"] == "from Zoho"


def test_a_lost_answer_on_an_edit_is_settled_without_a_second_write(hub, zoho, ids):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"], notes="new note")
    zoho.mode = "lose_answer"
    assert hub.put(f"/v1/purchases/bills/{b['id']}", json=f).status_code == 504
    zoho.mode = ""
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 200, r.text
    assert len(zoho.writes()) == 2  # the create and one edit


@pytest.mark.parametrize("extra,words", [
    ({"discount": "5%"}, "a discount"), ({"currency_code": "USD"}, "foreign currency"),
    ({"is_reverse_charge_applied": True}, "reverse charge"), ({"entity_type": "self_billed_invoice"}, "Self-billed"),
])  # fmt: skip
def test_a_draft_the_form_cannot_show_fully_is_left_to_zoho(hub, zoho, ids, extra, words):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"])
    next(iter(zoho.bills.values())).update(extra)
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 422 and words in r.json()["detail"] and len(zoho.writes()) == 1


def test_form_options_come_from_our_copy_without_a_zoho_call(hub, db, zoho, ids):
    db.add(Bill(zoho_org_id=ORG, zoho_id="B9", bill_number="9", status="open", raw={
        "location_id": "LOC1", "location_name": "Rare Global Food Trading Corp.",
        "custom_fields": [{"index": 1, "label": "For Validation", "data_type": "check_box", "is_active": True}],
        "line_items": [{"tags": [{"tag_id": "TAG1", "tag_option_id": "O2"}, {"tag_id": "TAG9", "tag_option_id": "O9"}]},
                       {"tds_tax_id": "TDS2", "tds_tax_name": "Service", "tds_tax_percentage": 2, "tags": [
            {"tag_id": "TAG1", "tag_name": "Segment", "is_tag_mandatory": True, "tag_option_id": "O1",
             "tag_option_name": "B2B"}]}],
    }))  # fmt: skip
    db.commit()
    o = hub.get("/v1/purchases/bills/form-options").json()
    assert o["branches"][0]["id"] == "LOC1" and o["tds_taxes"][0]["percentage"] == 2
    assert o["tags"][0]["required"] and o["tags"][0]["options"] == [{"id": "O1", "name": "B2B"}]
    assert o["custom_fields"] == [{"index": "1", "label": "For Validation"}]
    assert zoho.sent == []


def test_the_lookup_finds_vendors_and_items_by_part_of_the_name_without_a_zoho_call(hub, db, zoho, ids):
    db.add(Vendor(zoho_org_id=ORG, zoho_id="V3", contact_name="Acme Old", status="inactive"))
    db.commit()
    v = hub.get("/v1/purchases/bills/lookup/vendors", params={"q": "acme"}).json()["items"]
    assert [x["name"] for x in v] == ["Acme Supply"]  # the inactive one is not offered
    assert hub.get("/v1/purchases/bills/lookup/vendors", params={"q": "%"}).json()["items"] == []
    i = hub.get("/v1/purchases/bills/lookup/items", params={"q": "ham"}).json()["items"]
    assert i[0]["name"] == "PORK HAM" and i[0]["unit"] == "kg"
    assert hub.get("/v1/purchases/bills/lookup/accounts").status_code == 422 and zoho.sent == []


def test_changes_typed_after_a_lost_answer_are_reported_as_not_saved(hub, zoho, ids):
    zoho.mode = "lose_answer"
    assert hub.post("/v1/purchases/bills", json=form(ids)).status_code == 504
    zoho.mode = ""
    out = draft(hub, ids, notes="typed later")
    assert out["not_kept"] == ["What you changed after the first try. Edit the draft to add it"]
    assert len(zoho.writes()) == 1


def test_a_draft_submitted_in_zoho_after_a_lost_edit_answer_does_not_lock_saving(hub, zoho, ids):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"], notes="new note")
    zoho.mode = "lose_answer"
    assert hub.put(f"/v1/purchases/bills/{b['id']}", json=f).status_code == 504
    zoho.mode = ""
    next(iter(zoho.bills.values())).update(status="pending_approval", last_modified_time=zoho.stamp())
    r = hub.put(f"/v1/purchases/bills/{b['id']}", json=f)
    assert r.status_code == 200 and r.json()["status"] == "pending_approval"
    assert hub.get("/v1/purchases/bills/saving").json()["enabled"] is True


def test_the_same_moment_written_differently_is_not_a_conflict(hub, zoho, ids):
    b = draft(hub, ids)
    f = edit_form(hub, ids, b["id"])
    f["expected_modified"] = f["expected_modified"].replace("+0800", "+08:00")
    assert hub.put(f"/v1/purchases/bills/{b['id']}", json=f).status_code == 200


def test_two_saves_at_once_wait_for_each_other(db, hub, ids):
    from app.bill_save import SaveProblem, one_at_a_time

    with one_at_a_time(db), pytest.raises(SaveProblem, match="right now"), one_at_a_time(db, wait=0.3):
        pass
    with one_at_a_time(db, wait=0.3):  # and it is free again
        pass


def test_an_employee_login_entry_holds_a_hash_and_not_the_password(capsys):
    from app.tools.employee import entry, main

    assert main(["Maria Santos", "maria"]) == 0
    out = capsys.readouterr().out
    password = re.search(r"shown once\): (\S+)", out).group(1)
    line = re.search(r"DASHBOARD_EMPLOYEES: (.+)", out).group(1)
    assert password not in line and line.startswith("Maria Santos|maria|purchases|100000.")
    salt = bytes.fromhex(line.split(".")[1])
    assert entry("Maria Santos", "maria", "purchases", password, salt) == line
