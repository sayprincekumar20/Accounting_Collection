from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, ClientMessage, Escalation, Promise

CID = "ACME___a@x.ph"
KEY = {"X-API-Key": "test-key"}


def fake_client(cid=CID):
    return {
        "client_id": cid, "client_name": "ACME", "internal_account": False, "sales_team": True,
        "branches": [{"details": [
            {"invoice_number": "1", "balance": 100, "due_date": "2026-11-01", "status": "OVERDUE"},
            {"invoice_number": "2", "balance": 50, "due_date": "2026-11-10", "status": "OVERDUE"},
        ]}],
    }  # fmt: skip


@pytest.fixture()
def api(client, monkeypatch):
    monkeypatch.setattr("app.api.context.build_clients", lambda *a, **k: [fake_client()])
    monkeypatch.setattr("app.api.approvals.build_clients", lambda *a, **k: [fake_client()])
    client.headers.update(KEY)
    return client


def msg(**over):
    return {"channel": "email", "direction": "in", "body": "hello", **over}


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_message_stored_and_audited(api, db):
    r = api.post(f"/v1/clients/{CID}/messages", json=msg(external_id="e1"))
    assert r.status_code == 201 and r.json()["duplicate"] is False
    assert count(db, ClientMessage) == 1
    assert (
        db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "context.message")) == 1
    )


def test_same_external_id_is_one_row(api, db):
    api.post(f"/v1/clients/{CID}/messages", json=msg(external_id="e1"))
    r = api.post(f"/v1/clients/{CID}/messages", json=msg(external_id="e1"))
    assert r.status_code == 201 and r.json()["duplicate"] is True
    assert count(db, ClientMessage) == 1


def test_huge_body_is_truncated_not_rejected(api, db):
    assert api.post(f"/v1/clients/{CID}/messages", json=msg(body="x" * 100_000)).status_code == 201
    assert len(db.scalar(select(ClientMessage.body))) == 8000


def test_unknown_client_404_and_nothing_stored(api, db):
    assert api.post("/v1/clients/NOPE___n@x.ph/messages", json=msg()).status_code == 404
    assert (
        api.post(
            "/v1/promises", json={"client_id": "NOPE", "promise_date": "2099-01-01", "reason": "r"}
        ).status_code
        == 404
    )
    assert count(db, ClientMessage) == 0 and count(db, Promise) == 0


def test_past_or_bad_promise_date_is_422_and_not_stored(api, db):
    for d in ("2020-01-01", "not-a-date"):
        r = api.post("/v1/promises", json={"client_id": CID, "promise_date": d, "reason": "payment_promise"})
        assert r.status_code == 422
    assert count(db, Promise) == 0


def test_future_promise_stored(api, db):
    d = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
    assert (
        api.post(
            "/v1/promises", json={"client_id": CID, "promise_date": d, "reason": "payment_promise"}
        ).status_code
        == 201
    )
    assert db.scalar(select(Promise.status)) == "open"


def test_escalation_ref_and_resolve(api, db):
    ref = api.post("/v1/escalations", json={"client_id": CID, "reason": "dispute", "summary": "s"}).json()[
        "ref"
    ]
    assert ref.startswith("acme-") and len(ref.split("-")) == 3
    assert api.patch(f"/v1/escalations/{ref}", json={"status": "resolved"}).status_code == 200
    assert db.scalar(select(Escalation.resolved_at)) is not None
    assert api.patch("/v1/escalations/missing", json={"status": "open"}).status_code == 404


def test_endpoints_need_the_service_key(client):
    client.headers.pop("X-API-Key")
    for call in (
        lambda: client.post(f"/v1/clients/{CID}/messages", json=msg()),
        lambda: client.get("/v1/escalations"),
        lambda: client.get(f"/v1/clients/{CID}/context"),
    ):
        assert call().status_code == 401


def test_context_with_12_messages_returns_10_newest(api):
    for i in range(12):
        api.post(
            f"/v1/clients/{CID}/messages",
            json=msg(
                external_id=f"e{i}",
                body=f"m{i}",
                occurred_at=(datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=i)).isoformat(),
            ),
        )
    ctx = api.get(f"/v1/clients/{CID}/context").json()
    assert [m["body"] for m in ctx["last_messages"]][0] == "m11" and len(ctx["last_messages"]) == 10


def test_context_for_client_with_nothing(api):
    ctx = api.get(f"/v1/clients/{CID}/context").json()
    assert ctx["last_messages"] == [] and ctx["open_promise"] is None and ctx["note"] == ""
    assert ctx["escalations_open"] == [] and ctx["scope"]["approved"] is False


def test_context_shows_open_escalation_and_note(api):
    api.post(f"/v1/clients/{CID}/messages", json=msg())
    api.post("/v1/escalations", json={"client_id": CID, "reason": "disputes DR 4412", "channel": "email"})
    ctx = api.get(f"/v1/clients/{CID}/context").json()
    assert len(ctx["escalations_open"]) == 1 and "disputes DR 4412" in ctx["note"]


def test_escalation_list_filters_by_status(api):
    a = api.post("/v1/escalations", json={"client_id": CID, "reason": "a"}).json()["ref"]
    api.post("/v1/escalations", json={"client_id": CID, "reason": "b"})
    api.patch(f"/v1/escalations/{a}", json={"status": "resolved"})
    assert api.get("/v1/escalations?status=open").json()["count"] == 1
