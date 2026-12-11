import pytest
from sqlalchemy import select

from app.api.approvals import get_n8n_hooks, get_n8n_tables
from app.domain.common import dumps, parse_json
from app.main import create_app
from app.models import Approval, ApprovalBatch, AuditLog
from tests.fakes import FakeHooks, FakeTables

CLIENT = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"
ACTOR = {"X-Acting-User": "Prince%20Kumar"}


def inv(number, bal):
    return {"invoice_number": number, "balance": bal, "amount": bal, "status": "OVERDUE"}


def clients_table():
    return [
        {
            "id": 1, "client_id": CLIENT, "client_name": "ZOHO FORM TEST ACCOUNT", "collection_amount": 311.12,
            "overdue_total": 311.12, "current_total": 0, "invoice_numbers": "TEst, test sampleee, ONGOING TEST",
            "excluded_invoices_data": "",
            "branches_data": dumps([{
                "branch_name": "ZOHO FORM TEST ACCOUNT", "collection_amount": 311.12, "overdue_total": 311.12, "current_total": 0,
                "invoice_details": dumps([inv("TEst", 10), inv("test sampleee", 1.12), inv("ONGOING TEST", 300)]),
            }]),
        }
    ]  # fmt: skip


@pytest.fixture()
def world(db, client):
    tables = FakeTables({"clients": clients_table(), "approvals": [], "approval_batches": []})
    hooks = FakeHooks()
    client.app.dependency_overrides[get_n8n_tables] = lambda: tables
    client.app.dependency_overrides[get_n8n_hooks] = lambda: hooks
    return client, tables, hooks, db


def go_core(client):
    r = client.put("/v1/switches/wave1.approvals", json={"mode": "core"}, headers=ACTOR)
    assert r.status_code == 200


def body(**over):
    return {
        "items": [
            {
                "client_id": CLIENT,
                "client_name": "ZOHO FORM TEST ACCOUNT",
                "approved": True,
                "excluded_invoices": ["ONGOING TEST"],
            }
        ],
        **over,
    }


def test_while_the_switch_is_on_n8n_a_real_approval_is_refused_and_nothing_changes(world):
    client, tables, hooks, db = world
    r = client.post("/v1/approvals", json=body(), headers=ACTOR)
    assert r.status_code == 409 and "still goes through n8n" in r.json()["detail"]
    assert tables.tables["approvals"] == [] and db.scalars(select(Approval)).all() == []


def test_dry_run_records_the_plan_and_writes_nothing_anywhere(world):
    client, tables, hooks, db = world
    r = client.post("/v1/approvals", json=body(dry_run=True), headers=ACTOR)
    out = r.json()
    assert r.status_code == 200 and out["dry_run"] is True and out["selection_updated"] == [CLIENT]
    assert tables.tables["approvals"] == [] and tables.tables["clients"][0]["collection_amount"] == 311.12
    assert hooks.calls == [] and db.scalars(select(Approval)).all() == []
    log = db.scalars(select(AuditLog).where(AuditLog.action == "approvals.dry_run")).one()
    assert log.actor == "Prince Kumar" and log.detail["approved"] == 1


def test_an_approval_in_core_mode_is_saved_here_mirrored_to_n8n_and_the_pdf_is_requested(world):
    client, tables, hooks, db = world
    go_core(client)
    r = client.post("/v1/approvals", json=body(), headers=ACTOR)
    out = r.json()
    assert (
        r.status_code == 200
        and out["ok"]
        and out["saved"] == 1
        and out["pdf_requested"] == 1
        and out["warnings"] == []
    )

    # here: the approval, its batch and an audit line, all stamped with the acting name
    a = db.scalars(select(Approval)).one()
    assert a.company_key == "zoho form test account" and a.approved and a.approved_by == "Prince Kumar"
    assert a.excluded_invoices == ["ONGOING TEST"]
    batch = db.scalars(select(ApprovalBatch)).one()
    assert (
        batch.approved_by == "Prince Kumar"
        and float(batch.balance_at_approval) == 311.12
        and batch.client_count == 1
    )
    assert (
        db.scalars(select(AuditLog).where(AuditLog.action == "approvals.saved")).one().actor == "Prince Kumar"
    )

    # n8n's tables got what workflow 28 would have written
    (row,) = tables.tables["approvals"]
    assert (
        row["company_key"] == "zoho form test account"
        and row["approved_by"] == "Prince Kumar"
        and row["excluded_invoices"] == '["ONGOING TEST"]'
    )
    (nb,) = tables.tables["approval_batches"]
    assert nb["batch_id"] == batch.batch_id and nb["balance_at_approval"] == 311.12
    c = tables.tables["clients"][0]
    assert c["collection_amount"] == 11.12 and c["invoice_numbers"] == "TEst, test sampleee"
    assert [e["invoice"]["invoice_number"] for e in parse_json(c["excluded_invoices_data"], [])] == [
        "ONGOING TEST"
    ]
    assert hooks.calls == [([CLIENT], "Prince Kumar")]


def test_approving_again_updates_the_company_instead_of_adding_a_second_row_and_removal_restores_the_invoices(
    world,
):
    client, tables, hooks, db = world
    go_core(client)
    client.post("/v1/approvals", json=body(), headers=ACTOR)
    client.post(
        "/v1/approvals",
        json={"items": [{"client_id": CLIENT, "approved": False}]},
        headers={"X-Acting-User": "Ana"},
    )
    assert len(tables.tables["approvals"]) == 1 and len(db.scalars(select(Approval)).all()) == 1
    row = tables.tables["approvals"][0]
    assert row["approved"] is False and row["approved_by"] == "Ana" and row["excluded_invoices"] == ""
    c = tables.tables["clients"][0]
    assert c["collection_amount"] == 311.12 and c["excluded_invoices_data"] == ""
    assert len(db.scalars(select(ApprovalBatch)).all()) == 1  # a removal is not a batch


def test_if_writing_to_n8n_fails_the_approval_stays_saved_here_and_the_caller_is_told(world):
    client, tables, hooks, db = world
    go_core(client)
    tables.fail_on = "insert"
    r = client.post("/v1/approvals", json=body(), headers=ACTOR)
    assert r.status_code == 502 and r.json()["detail"]["saved_in_backend"] is True
    assert db.scalars(select(Approval)).one().approved is True
    assert (
        db.scalars(select(AuditLog).where(AuditLog.action == "approvals.mirror_failed")).one().actor
        == "Prince Kumar"
    )
    assert hooks.calls == []  # no PDF is requested for an approval n8n has not seen


def test_a_pdf_hook_problem_is_a_warning_not_a_failure(world):
    client, tables, hooks, db = world
    go_core(client)
    hooks.fail = True
    r = client.post("/v1/approvals", json=body(), headers=ACTOR)
    assert r.status_code == 200 and r.json()["pdf_requested"] == 0
    assert "Statement PDFs were not started" in r.json()["warnings"][0]
    assert tables.tables["approvals"][0]["approved"] is True


def test_unknown_clients_are_reported_and_bad_requests_are_refused(world):
    client, tables, hooks, db = world
    go_core(client)
    r = client.post(
        "/v1/approvals",
        json={"items": [{"client_id": "GHOST___x", "approved": True, "excluded_invoices": []}]},
        headers=ACTOR,
    )
    assert r.json()["skipped"] == [{"client_id": "GHOST___x", "reason": "client row not found"}]
    assert client.post("/v1/approvals", json={"items": []}, headers=ACTOR).status_code == 422
    assert client.post("/v1/approvals", json=body()).status_code == 400  # no acting name
    assert (
        client.post("/v1/approvals", json=body(), headers={"X-API-Key": "wrong", **ACTOR}).status_code == 401
    )


def test_the_real_app_object_uses_the_same_routes():
    assert "/v1/approvals" in create_app().openapi()["paths"]


def test_the_choice_per_invoice_is_stored_and_listed_but_not_mirrored_to_n8n(world):
    client, tables, hooks, db = world
    go_core(client)
    plan = {
        "TEst": {"pdf": True, "text": True, "call": False},
        "test sampleee": {"pdf": True, "text": False, "call": False},
        "ONGOING TEST": {"pdf": True, "text": True, "call": True},  # unticked below: dropped
    }
    item = body()["items"][0] | {"invoice_plan": plan}
    r = client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR)
    assert r.status_code == 200
    stored = db.scalars(select(Approval)).one()
    assert stored.invoice_plan == {
        "TEst": {"pdf": True, "text": True, "call": False},
        "test sampleee": {"pdf": True, "text": False, "call": False},
    }
    assert "invoice_plan" not in tables.tables["approvals"][0]
    listed = client.get("/v1/approvals").json()
    assert listed["count"] == 1
    assert listed["approvals"][0]["invoice_plan"]["TEst"] == {"pdf": True, "text": True, "call": False}
    assert listed["approvals"][0]["excluded_invoices"] == ["ONGOING TEST"]


def test_removing_an_approval_clears_the_choices(world):
    client, tables, hooks, db = world
    go_core(client)
    item = body()["items"][0] | {"invoice_plan": {"TEst": {"pdf": True, "text": True, "call": True}}}
    client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR)
    client.post(
        "/v1/approvals",
        json={"items": [{"client_id": CLIENT, "client_name": "x", "approved": False}]},
        headers=ACTOR,
    )
    assert db.scalars(select(Approval)).one().invoice_plan == {}


def test_every_approval_is_kept_in_the_history_with_the_invoices_of_that_moment(world):
    from app.models import ApprovalHistory

    client, tables, hooks, db = world
    go_core(client)
    client.post("/v1/approvals", json=body(), headers=ACTOR)
    client.post(
        "/v1/approvals",
        json={
            "items": [{"client_id": CLIENT, "client_name": "x", "approved": False, "note": "payment plan"}]
        },
        headers=ACTOR,
    )
    rows = db.scalars(select(ApprovalHistory).order_by(ApprovalHistory.id)).all()
    assert [r.approved for r in rows] == [True, False]
    assert {i["invoice_number"] for i in rows[0].invoices} == {"TEst", "test sampleee", "ONGOING TEST"}
    assert rows[0].excluded_invoices == ["ONGOING TEST"] and rows[1].note == "payment plan"
    out = client.get("/v1/approvals/history", params={"client_id": CLIENT}).json()
    assert out["count"] == 2 and out["history"][0]["approved"] is False


def test_an_unlocked_5_plus_client_is_saved_here_but_never_mirrored_as_unlocked_to_n8n(world, monkeypatch):
    import app.api.approvals as api

    client, tables, hooks, db = world
    go_core(client)
    monkeypatch.setattr(api, "multibranch_client_ids", lambda clients: {CLIENT})
    monkeypatch.setattr(api, "build_clients", lambda *a, **k: [])
    item = body()["items"][0] | {
        "allow_multibranch": True,
        "invoice_plan": {"TEst": {"pdf": True, "text": True, "call": True}},
    }
    assert client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR).status_code == 200
    stored = db.scalars(select(Approval)).one()
    assert stored.allow_multibranch is True and stored.invoice_plan["TEst"]["call"] is True
    assert tables.tables["approvals"][0]["allow_multibranch"] in (False, "false")
    assert client.get("/v1/approvals").json()["approvals"][0]["allow_multibranch"] is True


def test_a_batch_records_where_the_approval_came_from_and_its_note(world):
    client, tables, hooks, db = world
    go_core(client)
    payload = body() | {"source": "assistant_list", "note": "List: December follow-ups.xlsx"}
    assert client.post("/v1/approvals", json=payload, headers=ACTOR).status_code == 200
    batch = db.scalars(select(ApprovalBatch)).one()
    assert batch.source == "assistant_list" and batch.note == "List: December follow-ups.xlsx"
