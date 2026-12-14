import pytest
from sqlalchemy import select

from app.api.approvals import get_client_tables
from app.models import DashboardLog
from tests.fakes import FakeTables

ACTOR = {"X-Acting-User": "Mar%C3%ADa%20Santos"}
ROW = {
    "timestamp": "2026-11-30T03:14:59.001Z", "user_name": "María Santos", "session_id": "sess-1", "page": "/escalations",
    "action_id": "diagnose_issue", "kind": "read", "args": '{"issue":"X"}', "status": "OK", "result_summary": "diagnose_issue: SYSTEM X",
}  # fmt: skip


@pytest.fixture()
def world(db, client):
    tables = FakeTables({"assistant_audit_log": []})
    client.app.dependency_overrides[get_client_tables] = lambda: tables
    return client, tables, db


def go_core(client):
    assert client.put("/v1/switches/wave1.logs", json={"mode": "core"}, headers=ACTOR).status_code == 200


def test_while_the_switch_is_on_n8n_a_real_log_line_is_refused(world):
    client, tables, db = world
    r = client.post("/v1/dashboard-log", json=ROW, headers=ACTOR)
    assert r.status_code == 409 and db.scalars(select(DashboardLog)).all() == []


def test_a_dry_run_stores_nothing_anywhere(world):
    client, tables, db = world
    r = client.post("/v1/dashboard-log", json={**ROW, "dry_run": True}, headers=ACTOR)
    assert r.status_code == 200 and r.json() == {"ok": True, "dry_run": True}
    assert tables.tables["assistant_audit_log"] == [] and db.scalars(select(DashboardLog)).all() == []


def test_a_log_line_is_stored_here_and_mirrored_to_n8n_exactly_as_workflow_24_would_store_it(world):
    client, tables, db = world
    go_core(client)
    r = client.post("/v1/dashboard-log", json=ROW, headers=ACTOR)
    assert r.status_code == 200 and r.json() == {"ok": True, "dry_run": False}
    stored = db.scalars(select(DashboardLog)).one()
    assert (stored.user_name, stored.action_id, stored.status, stored.args) == (
        "María Santos",
        "diagnose_issue",
        "OK",
        '{"issue":"X"}',
    )
    assert stored.at.isoformat() == "2026-11-30T03:14:59.001000+00:00"
    assert tables.tables["assistant_audit_log"] == [ROW]  # the nine columns, as n8n's workflow stores them


def test_a_browser_error_report_is_logged_the_same_way(world):
    client, tables, db = world
    go_core(client)
    report = {"user_name": "(browser)", "action_id": "client_error", "kind": "ui", "status": "ERROR", "page": "/clients",
              "args": '{"where":"render"}', "result_summary": "TypeError: x is undefined"}  # fmt: skip
    r = client.post("/v1/dashboard-log", json=report, headers={"X-Acting-User": "(browser)"})
    assert r.status_code == 200
    logged = tables.tables["assistant_audit_log"][0]
    assert logged["user_name"] == "(browser)" and logged["timestamp"].endswith(
        "+08:00"
    )  # stamped now in Manila time


def test_if_writing_to_n8n_fails_the_line_stays_here_and_the_caller_is_told(world):
    client, tables, db = world
    go_core(client)
    tables.fail_on = "insert"
    r = client.post("/v1/dashboard-log", json=ROW, headers=ACTOR)
    assert r.status_code == 502 and r.json()["detail"]["saved_in_backend"] is True
    assert len(db.scalars(select(DashboardLog)).all()) == 1


def test_recent_lines_can_be_listed_and_filtered(world):
    client, tables, db = world
    go_core(client)
    client.post("/v1/dashboard-log", json=ROW, headers=ACTOR)
    client.post(
        "/v1/dashboard-log", json={**ROW, "action_id": "list_issues", "status": "ERROR"}, headers=ACTOR
    )
    items = client.get("/v1/dashboard-log").json()["items"]
    assert [i["action_id"] for i in items] == ["list_issues", "diagnose_issue"]
    only = client.get("/v1/dashboard-log", params={"action_id": "diagnose_issue"}).json()["items"]
    assert [i["status"] for i in only] == ["OK"]


def test_a_line_needs_the_acting_name_and_the_key(world):
    client, tables, db = world
    go_core(client)
    assert client.post("/v1/dashboard-log", json=ROW).status_code == 400
    assert (
        client.post("/v1/dashboard-log", json=ROW, headers={"X-API-Key": "wrong", **ACTOR}).status_code == 401
    )
