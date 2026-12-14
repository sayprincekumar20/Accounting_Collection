"""Escalations that live in this backend: shown to the Escalations page in the old row shape, and updatable by the
AR team's worklist (status, who handled it, note) without touching n8n."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.api.approvals import get_client_tables
from app.domain.compat_rows import escalation_row
from app.models import AuditLog, Escalation
from tests.fakes import FakeTables

ACTOR = {"X-Acting-User": "Mar%C3%ADa%20Santos"}
WHEN = datetime(2026, 12, 3, 1, 2, 3, tzinfo=UTC)


def esc(**kw):
    base = dict(
        ref="ESC-1", client_id="ACME___a@b.co", company_key="acme", client_name="ACME", channel="sms",
        reason="wants a statement", summary="s", status="open", created_at=WHEN,
    )  # fmt: skip
    return Escalation(**{**base, **kw})


def test_the_row_has_what_the_escalations_page_and_worklist_read():
    row = escalation_row(esc())
    assert row["entry_id"] == "ESC-1" and row["status"] == "OPEN" and row["handled_by"] == ""
    assert row["ar_note"] == "" and row["timestamp"] == "2026-12-03T01:02:03+00:00"


def test_statuses_use_the_worklist_words():
    assert escalation_row(esc(status="in_progress"))["status"] == "IN_PROGRESS"
    done = escalation_row(esc(status="resolved", resolved_at=WHEN, assigned_to="María", ar_note="Sent"))
    assert done["status"] == "DONE" and done["handled_by"] == "María" and done["ar_note"] == "Sent"
    assert done["handled_at"] == "2026-12-03T01:02:03+00:00"


def test_the_ar_team_can_work_a_backend_escalation_without_n8n(db, client):
    client.app.dependency_overrides[get_client_tables] = lambda: FakeTables(
        {"escalations": [], "issue_log": []}
    )
    db.add(esc())
    db.commit()
    assert client.put("/v1/switches/wave3.messages", json={"mode": "core"}, headers=ACTOR).status_code == 200
    r = client.post(
        "/v1/escalations/status",
        json={"entry_id": "ESC-1", "status": "IN_PROGRESS", "note": "Calling them"},
        headers=ACTOR,
    )
    assert r.status_code == 200 and r.json()["updated"] == 1
    db.expire_all()
    row = db.scalars(select(Escalation)).one()
    assert (row.status, row.assigned_to, row.ar_note, row.resolved_at) == (
        "in_progress",
        "María Santos",
        "Calling them",
        None,
    )
    client.post("/v1/escalations/status", json={"entry_id": "ESC-1", "status": "DONE"}, headers=ACTOR)
    db.expire_all()
    row = db.scalars(select(Escalation)).one()
    assert row.status == "resolved" and row.resolved_at is not None
    assert db.scalars(select(AuditLog).where(AuditLog.action == "escalation.status")).all()
    page = client.get("/v1/compat/tables/escalations", headers={"X-API-Key": "test-key"}).json()["rows"]
    assert page[0]["status"] == "DONE" and page[0]["handled_by"] == "María Santos"


def test_with_both_switches_on_n8n_a_real_change_is_still_refused(db, client):
    client.app.dependency_overrides[get_client_tables] = lambda: FakeTables(
        {"escalations": [], "issue_log": []}
    )
    r = client.post("/v1/escalations/status", json={"entry_id": "ESC-1", "status": "DONE"}, headers=ACTOR)
    assert r.status_code == 409
