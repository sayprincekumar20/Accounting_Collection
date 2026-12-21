"""Shared Zoho rate limiter: one budget for rgf-core and rgf-purchases, kept in the small `zoho_gate` database."""

import os

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.zoho_client import RateGate, ZohoClient, ZohoError
from app.zoho_gate import FallbackGate, SharedGate, ZohoBudgetExhausted

GATE_DB = os.environ.get("ZOHO_GATE_TEST_URL", "postgresql+psycopg://rgf:rgf@localhost:5432/zoho_gate_test")


@pytest.fixture()
def engine():
    eng = create_engine(GATE_DB, future=True)
    try:
        with eng.begin() as conn:
            conn.execute(text("drop table if exists zoho_budget, zoho_limits"))
    except OperationalError as exc:
        pytest.skip(f"zoho_gate test database not available: {exc}")
    yield eng
    eng.dispose()


def gate(engine, service="core", minute=60, day=0, sleep=None):
    return SharedGate(
        GATE_DB, org_id="826683343", service=service, minute_limit=minute, day_limit=day,
        sleep=sleep or (lambda s: None), engine=engine,
    )  # fmt: skip


def set_org_limit(engine, kind, n):
    gate(engine).ensure_schema()
    with engine.begin() as conn:
        conn.execute(
            text("insert into zoho_limits (scope, window_kind, max_calls) values ('org:826683343', :k, :n)"),
            {"k": kind, "n": n},
        )


def counts(engine):
    with engine.connect() as conn:
        return {
            (s, k): u
            for s, k, u in conn.execute(text("select scope, window_kind, used from zoho_budget")).all()
        }


def test_every_call_is_counted_for_the_service_and_the_organisation(engine):
    g = gate(engine)
    for _ in range(3):
        g.wait()
    c = counts(engine)
    assert c[("svc:826683343:core", "minute")] == 3
    assert c[("svc:826683343:core", "day")] == 3
    assert c[("org:826683343", "minute")] == 3
    assert c[("org:826683343", "day")] == 3


def test_schema_creation_is_safe_to_repeat(engine):
    gate(engine).ensure_schema()
    gate(engine).ensure_schema()
    gate(engine).wait()


def test_two_services_share_the_organisation_minute_and_neither_goes_over_it(engine):
    set_org_limit(engine, "minute", 5)
    waits = []

    def sleep(s):
        waits.append(s)
        with engine.begin() as conn:  # the next minute starts
            conn.execute(text("delete from zoho_budget where window_kind = 'minute'"))

    core, purchases = gate(engine, "core", sleep=sleep), gate(engine, "purchases", sleep=sleep)
    for _ in range(3):
        core.wait()
    for _ in range(2):
        purchases.wait()
    assert waits == []
    purchases.wait()  # sixth call in the same minute: has to wait for the next minute
    assert len(waits) == 1
    assert counts(engine)[("org:826683343", "minute")] == 1


def test_a_service_cannot_go_over_its_own_minute_share(engine):
    waits = []

    def sleep(s):
        waits.append(s)
        with engine.begin() as conn:
            conn.execute(text("delete from zoho_budget where window_kind = 'minute'"))

    g = gate(engine, "purchases", minute=2, sleep=sleep)
    g.wait()
    g.wait()
    assert waits == []
    g.wait()
    assert len(waits) == 1


def test_a_refused_call_is_not_counted_anywhere(engine):
    set_org_limit(engine, "day", 2)
    g = gate(engine)
    g.wait()
    g.wait()
    with pytest.raises(ZohoBudgetExhausted):
        g.wait()
    c = counts(engine)
    assert c[("org:826683343", "day")] == 2
    assert c[("svc:826683343:core", "minute")] == 2  # the third attempt was rolled back


def test_a_service_daily_cap_stops_only_that_service(engine):
    purchases, core = gate(engine, "purchases", day=2), gate(engine, "core")
    purchases.wait()
    purchases.wait()
    with pytest.raises(ZohoBudgetExhausted, match="this service"):
        purchases.wait()
    core.wait()  # collections is not affected


def test_routine_calls_stop_at_85_percent_of_the_day_and_essential_ones_continue(engine):
    set_org_limit(engine, "day", 20)
    g = gate(engine)
    for _ in range(17):
        g.wait("routine")
    with pytest.raises(ZohoBudgetExhausted, match="routine"):
        g.wait("routine")
    g.wait("essential")
    assert counts(engine)[("org:826683343", "day")] == 18


def test_usage_reports_today_for_the_organisation_and_each_service(engine):
    set_org_limit(engine, "day", 1000)
    gate(engine, "core").wait()
    gate(engine, "purchases", day=800).wait()
    rows = {u.scope: u for u in gate(engine, "purchases", day=800).usage()}
    assert rows["org:826683343"].day == 2 and rows["org:826683343"].day_limit == 1000
    assert rows["svc:826683343:purchases"].day_limit == 800
    assert rows["svc:826683343:core"].day == 1


def test_an_unreachable_gate_database_falls_back_to_the_local_gate():
    broken = SharedGate("postgresql+psycopg://nobody:x@127.0.0.1:1/none", org_id="1", service="core")
    local = RateGate(limit=5)
    fb = FallbackGate(broken, local)
    fb.wait()  # no exception: collections keeps working
    assert len(local._stamps) == 1


def test_a_used_up_budget_reaches_zoho_callers_as_a_zoho_error(engine):
    set_org_limit(engine, "day", 1)
    g = FallbackGate(gate(engine), RateGate(limit=5))
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="gate-test")

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(200, json={"invoices": []})

    client = ZohoClient(s, httpx.Client(transport=httpx.MockTransport(handler)), gate=g)
    with pytest.raises(ZohoError, match="budget"):
        client.inventory_read("invoices")  # token call takes the one slot, the read is refused


def test_without_a_gate_url_the_old_in_process_gate_is_used(monkeypatch):
    import app.zoho_client as zc

    monkeypatch.setattr(zc, "_GATE", None)
    assert isinstance(zc.shared_gate(Settings(zoho_gate_url="")), RateGate)
    monkeypatch.setattr(zc, "_GATE", None)
    assert isinstance(zc.shared_gate(Settings(zoho_gate_url=GATE_DB)), FallbackGate)
    monkeypatch.setattr(zc, "_GATE", None)


def test_parallel_callers_from_two_services_never_overshoot_the_organisation_limit(engine):
    import threading

    set_org_limit(engine, "minute", 50)

    class Stop(Exception):
        pass

    def stop(_):
        raise Stop()

    ok = []
    lock = threading.Lock()

    def run(service):
        g = SharedGate(GATE_DB, org_id="826683343", service=service, minute_limit=100, sleep=stop)
        for _ in range(20):
            try:
                g.wait()
            except Stop:
                return
            with lock:
                ok.append(service)

    threads = [threading.Thread(target=run, args=(s,)) for s in ("core", "purchases") * 3]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 50
    assert counts(engine)[("org:826683343", "minute")] == 50
