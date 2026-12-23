"""Nightly catch-up and weekly deletion check, against the fake Zoho Books of test_documents."""

import datetime as dt

import httpx
from sqlalchemy import select

from app.config import Settings
from app.models import Bill, SyncRun, SyncState, Vendor
from app.sync import scheduled
from app.sync.importer import RESERVED, import_module
from app.zoho_books import ZohoBooksClient
from app.zoho_gate import ZohoBudgetExhausted
from tests.test_documents import DOCS, ORG, FakeZoho, client, load_all, load_reference

# Window back to 1 Nov 2026: the fake's December documents are inside it, bill B0 (June 2025) is not.
DAYS = (dt.datetime.now(scheduled.MANILA).date() - dt.date(2026, 11, 1)).days


def nightly(db, zoho, modules=scheduled.NIGHTLY_ORDER):
    return scheduled.nightly(db, client(zoho), ORG, "test", DAYS, modules)


def weekly(db, zoho, modules=scheduled.ALL_ORDER):
    return scheduled.weekly(db, client(zoho), ORG, "test", DAYS, modules)


def details(zoho):
    return [p for p in zoho.seen if "/" in p]


def test_a_quiet_night_costs_list_calls_only_and_keeps_the_import_checkpoint(db):
    zoho = FakeZoho()
    load_all(db, zoho)
    db.get(SyncState, "bills").import_cursor = {"page": 7}  # pretend an import is half way
    db.commit()
    zoho.seen = []
    results = nightly(db, zoho)
    assert all(r["status"] == "done" for r in results), results
    assert details(zoho) == []  # nothing changed in Zoho: no detail calls
    assert {r["module"] for r in results} == set(scheduled.NIGHTLY_ORDER)
    st = db.get(SyncState, "bills")
    assert st.import_cursor == {"page": 7} and st.last_pull_at is not None
    assert (
        db.scalar(select(SyncRun.kind).where(SyncRun.module == "bills").order_by(SyncRun.id.desc()))
        == "nightly"
    )


def test_the_nightly_run_saves_a_change_a_webhook_missed(db):
    zoho = FakeZoho()
    load_all(db, zoho)
    from tests.test_documents import DOCS

    b2 = next(d for d in DOCS["bills"][2] if d["bill_id"] == "B2")
    old = dict(b2)
    try:
        b2.update(status="paid", balance=0, last_modified_time="2026-12-20T09:00:00+0800")
        zoho.seen = []
        r = nightly(db, zoho, ("bills",))[0]
        assert r["updated"] == 1 and details(zoho) == ["bills/B2"]
        db.expire_all()
        assert db.scalar(select(Bill.status).where(Bill.zoho_id == "B2")) == "paid"
    finally:
        b2.clear()
        b2.update(old)


def test_dated_documents_stop_at_the_window(db):
    zoho = FakeZoho(per_page=1)  # one bill per page: B2, B1, then B0 (2025)
    load_all(db, zoho)
    zoho.seen = []
    nightly(db, zoho, ("bills",))
    pages = [p for p in zoho.seen if p == "bills"]
    assert len(pages) == 3  # page 3 is B0, older than the window: stop there, no page 4


def test_the_weekly_check_marks_a_record_gone_from_zoho_and_unmarks_it_when_it_is_back(db):
    zoho = FakeZoho()
    load_all(db, zoho)
    from tests.test_documents import DOCS

    bills = DOCS["bills"][2]
    gone = next(d for d in bills if d["bill_id"] == "B2")
    bills.remove(gone)
    try:
        r = weekly(db, zoho, ("bills",))[0]
        assert r["status"] == "done" and r["deleted"] == 1
        db.expire_all()
        assert db.scalar(select(Bill.deleted_in_zoho).where(Bill.zoho_id == "B2")) is True
        assert db.scalar(select(Bill.deleted_in_zoho).where(Bill.zoho_id == "B1")) is False
        assert db.get(SyncState, "bills").last_weekly_check_at is not None
    finally:
        bills.insert(0, gone)
    weekly(db, zoho, ("bills",))
    db.expire_all()
    assert db.scalar(select(Bill.deleted_in_zoho).where(Bill.zoho_id == "B2")) is False


def test_old_documents_outside_the_window_are_never_marked(db):
    zoho = FakeZoho()
    load_all(db, zoho)
    from tests.test_documents import DOCS

    bills = DOCS["bills"][2]
    old = next(d for d in bills if d["bill_id"] == "B0")  # June 2025
    bills.remove(old)
    try:
        assert weekly(db, zoho, ("bills",))[0]["deleted"] == 0
    finally:
        bills.append(old)


def test_too_many_missing_records_are_reported_not_marked(db, monkeypatch):
    zoho = FakeZoho()
    load_all(db, zoho)
    monkeypatch.setattr(scheduled, "MIN_MISSING_GUARD", 0)
    monkeypatch.setattr(scheduled, "MAX_MISSING_SHARE", 0.0)
    from tests.test_documents import DOCS

    bills = DOCS["bills"][2]
    gone = bills.pop(0)
    try:
        r = weekly(db, zoho, ("bills",))[0]
        assert r["status"] == "failed" and r["deleted"] == 0
        assert "not marked as deleted" in r["errors"][0]["error"]
        db.expire_all()
        assert not any(db.scalars(select(Bill.deleted_in_zoho)))
        assert db.get(SyncState, "bills").last_weekly_check_at is None
    finally:
        bills.insert(0, gone)


def test_nothing_is_marked_when_the_list_could_not_be_read_to_the_end(db):
    zoho = FakeZoho()
    load_all(db, zoho)
    real = zoho.handler

    def broken(req):
        if req.url.path.endswith("/contacts"):
            import httpx

            return httpx.Response(500)
        return real(req)

    zoho.handler = broken
    r = weekly(db, zoho, ("vendors",))[0]
    assert r["status"] == "failed" and r["deleted"] == 0
    assert db.scalar(select(Vendor.deleted_in_zoho)) is False


def test_due_only_in_the_night_window_and_once_a_night(db):
    manila = scheduled.MANILA
    sunday_3am = dt.datetime(2026, 12, 27, 3, 0, tzinfo=manila)
    monday_3am = dt.datetime(2026, 12, 28, 3, 0, tzinfo=manila)
    monday_noon = dt.datetime(2026, 12, 28, 12, 0, tzinfo=manila)
    assert scheduled.due(db, monday_noon, 2, 6) == ([], [])
    w, n = scheduled.due(db, sunday_3am, 2, 6)
    assert w == list(scheduled.ALL_ORDER) and n == []
    w, n = scheduled.due(db, monday_3am, 2, 6)
    assert w == [] and n == list(scheduled.NIGHTLY_ORDER)
    db.add(SyncState(module="bills", import_status="done", import_cursor={}, records_total=0,
                     last_pull_at=dt.datetime(2026, 12, 28, 2, 10, tzinfo=manila)))  # fmt: skip
    db.commit()
    assert "bills" not in scheduled.due(db, monday_3am, 2, 6)[1]


class LimitedGate:
    def __init__(self, allow):
        self.allow, self.used = allow, 0

    def wait(self, priority="essential"):
        if self.used >= self.allow:
            raise ZohoBudgetExhausted("routine Zoho calls paused")
        self.used += 1

    def sleep(self, s):
        pass


def limited(zoho, allow):
    ZohoBooksClient._token.clear()
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-limited")
    return ZohoBooksClient(s, LimitedGate(allow), httpx.Client(transport=httpx.MockTransport(zoho.handler)))


def test_a_run_stopped_by_the_budget_continues_from_its_page_next_time(db):
    zoho = FakeZoho(per_page=1)
    load_all(db, zoho)
    changed = []
    for d in DOCS["bills"][2]:
        changed.append(dict(d))
        d["last_modified_time"] = "2026-12-21T09:00:00+0800"  # all three changed: each needs a detail call
    try:
        # token + list p1 + detail B2 + list p2, then refused at B1's detail
        r = scheduled.sweep(
            db, limited(zoho, 4), "bills", ORG, "test", "nightly", dt.date(2026, 11, 1), False
        )
        assert r["status"] == "paused" and r["updated"] == 1
        cur = db.get(SyncState, "bills").sweep_cursor
        assert cur["kind"] == "nightly" and cur["page"] == 2
        assert db.get(SyncState, "bills").import_cursor == {}  # the import's checkpoint is not touched
        zoho.seen = []
        r = scheduled.sweep(db, client(zoho), "bills", ORG, "test", "nightly", dt.date(2026, 11, 1), False)
        assert r["status"] == "done" and r["resumed"] is True
        assert "bills/B2" not in zoho.seen and "bills/B1" in zoho.seen  # page 1 was not read again
        assert db.get(SyncState, "bills").sweep_cursor == {}
    finally:
        for d, old in zip(DOCS["bills"][2], changed, strict=True):
            d.clear()
            d.update(old)


def test_a_record_only_missing_from_the_list_is_read_before_it_is_marked(db, monkeypatch):
    zoho = FakeZoho()
    load_all(db, zoho)
    real = zoho.handler

    def list_without_b1(req):  # B1 slipped between pages, but Zoho still has it
        res = real(req)
        if req.url.path.endswith("/bills"):
            body = res.json()
            body["bills"] = [b for b in body["bills"] if b["bill_id"] != "B1"]
            return httpx.Response(200, json=body)
        return res

    zoho.handler = list_without_b1
    r = weekly(db, zoho, ("bills",))[0]
    assert r["status"] == "done" and r["deleted"] == 0
    assert "bills/B1" in zoho.seen
    db.expire_all()
    assert db.scalar(select(Bill.deleted_in_zoho).where(Bill.zoho_id == "B1")) is False


def test_imports_by_hand_leave_the_reserve_for_the_nightly_catch_up(db):
    zoho = FakeZoho()
    load_reference(db, zoho)
    c = client(zoho)
    r = import_module(db, c, "bills", ORG, "test", call_cap_fn=lambda cl: cl.calls)  # no calls left
    assert r["status"] == "paused" and RESERVED in r["errors"][-1]["error"]
    assert r["created"] == 0  # the page was not half saved: the import continues from it later
    assert import_module(db, client(zoho), "bills", ORG, "test")["created"] == 3


def test_sync_status_lists_stopped_scheduled_runs_for_the_banner(db, client):  # client: the API fixture here
    db.add_all([
        SyncRun(kind="nightly", module="bills", status="paused",
                errors=[{"error": "Zoho budget: routine Zoho calls paused", "budget": True}]),
        SyncRun(kind="nightly", module="vendors", status="failed", errors=[{"error": "Zoho answered 500 for contacts"}]),
        SyncRun(kind="weekly", module="items", status="done"),
    ])  # fmt: skip
    db.commit()
    body = client.get("/v1/purchases/sync/status").json()
    att = body["schedule"]["attention"]
    assert [(a["module"], a["status"], a["budget"]) for a in att] == [
        ("bills", "paused", True),
        ("vendors", "failed", False),
    ]
    assert body["schedule"]["enabled"] is False


def test_sync_status_shows_live_counts_checkpoints_and_todays_webhooks(db, client):  # client: the API fixture
    from app.models import Event

    zoho = FakeZoho()
    load_all(db, zoho)
    db.execute(Bill.__table__.update().where(Bill.zoho_id == "B0").values(deleted_in_zoho=True))
    st = db.get(SyncState, "bills")
    st.sweep_cursor = {"kind": "nightly", "page": 3}
    now = dt.datetime.now(dt.UTC)
    db.add_all([
        Event(module="bills", zoho_id="B1", zoho_modified="a", status="done", processed_at=now,
              payload={"source": "webhook"}),
        Event(module="bills", zoho_id="B2", zoho_modified="b", status="done", processed_at=now,
              payload={"source": "zoho"}),
        Event(module="bills", zoho_id="B3", zoho_modified="c", status="received"),
    ])  # fmt: skip
    db.commit()
    body = client.get("/v1/purchases/sync/status").json()
    bills = next(m for m in body["modules"] if m["module"] == "bills")
    assert bills["records"] == 2 and bills["deleted_in_zoho"] == 1
    assert bills["stopped_run"] == {"kind": "nightly", "next_page": 3}
    w = body["webhooks_today"]
    assert (w["received"], w["saved_from_webhook"], w["read_from_zoho"], w["waiting"]) == (3, 1, 1, 1)


def test_the_nightly_run_leaves_the_last_calls_of_the_day_for_webhooks(db):
    zoho = FakeZoho(per_page=1)
    load_reference(db, zoho)  # no bills stored yet: each one needs a detail call
    c = client(zoho)
    r = scheduled.sweep(
        db, c, "bills", ORG, "test", "nightly", dt.date(2026, 11, 1), False, call_cap_fn=lambda cl: cl.calls
    )
    assert r["status"] == "paused" and r["created"] == 0
    assert "kept for webhooks" in r["errors"][-1]["error"]
    assert (db.get(SyncState, "bills").sweep_cursor or {}).get("page", 1) == 1  # next run starts at page 1


def test_routine_caps_keep_the_webhook_reserve(monkeypatch):
    from app import gate

    class G:
        svc = "svc:o:purchases"

        def usage(self):
            return [type("U", (), {"scope": "svc:o:purchases", "day": 600})()]

    class S:
        zoho_gate_day_limit = 800
        webhook_reserve = 150
        schedule_reserve = 150
        schedule_enabled = True

    monkeypatch.setattr(gate, "get_gate", lambda: G())
    monkeypatch.setattr(gate, "get_settings", lambda: S())
    c = type("C", (), {"calls": 10})()
    assert gate.sweep_call_cap(c) == 10 + 50  # 800 - 150 - 600
    assert gate.import_call_cap(c) == 10  # 800 - 300 - 600 < 0: nothing left for imports
