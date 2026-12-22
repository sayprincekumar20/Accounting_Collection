"""Nightly catch-up and weekly deletion check, against the fake Zoho Books of test_documents."""

import datetime as dt

from sqlalchemy import select

from app.models import Bill, SyncRun, SyncState, Vendor
from app.sync import scheduled
from tests.test_documents import ORG, FakeZoho, client, load_all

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
