"""Engine status and kill switch API."""

from sqlalchemy import delete, select

from app.models import AuditLog, EngineControl

H = {"x-api-key": "test-key", "x-acting-user": "Prince"}


def status(client):
    r = client.get("/v1/engine/status", headers=H)
    assert r.status_code == 200
    return r.json()


def test_status_in_the_default_environment_is_blocked_by_the_outbound_lock(client):
    s = status(client)
    assert s["mode"] == "n8n" and s["outbound_enabled"] is False
    assert s["blocked"] is True and "OUTBOUND_LOCKED" in s["blocked_by"]
    assert s["kill"] == {"all": False, "voice": False, "paused": []}
    assert s["scheduler"]["enabled"] is False


def test_the_kill_switch_can_be_turned_on_and_off_and_is_audited(client, db):
    r = client.post(
        "/v1/engine/kill-switch", headers=H, json={"key": "all", "on": True, "reason": "wrong list"}
    )
    assert r.status_code == 200 and r.json()["kill"]["all"] is True
    assert "KILL_ALL" in status(client)["blocked_by"]
    row = db.scalars(select(AuditLog).where(AuditLog.action == "engine.control")).one()
    assert row.actor == "Prince" and row.detail["reason"] == "wrong list"
    client.post("/v1/engine/kill-switch", headers=H, json={"key": "all", "on": False, "reason": "fixed"})
    assert "KILL_ALL" not in status(client)["blocked_by"]


def test_a_channel_and_voice_can_be_paused_separately(client):
    client.post("/v1/engine/kill-switch", headers=H, json={"key": "viber", "on": True, "reason": "route"})
    client.post("/v1/engine/kill-switch", headers=H, json={"key": "voice", "on": True, "reason": "calls"})
    kill = status(client)["kill"]
    assert kill["paused"] == ["viber"] and kill["voice"] is True and kill["all"] is False


def test_a_reason_is_required_and_unknown_keys_are_refused(client):
    assert (
        client.post(
            "/v1/engine/kill-switch", headers=H, json={"key": "all", "on": True, "reason": " "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/v1/engine/kill-switch", headers=H, json={"key": "pigeon", "on": True, "reason": "x"}
        ).status_code
        == 422
    )


def test_it_needs_the_service_key_and_a_named_person(client):
    anonymous = type(client)(client.app)  # the fixture's client carries the key
    assert anonymous.get("/v1/engine/status").status_code == 401
    body = {"key": "all", "on": True, "reason": "x"}
    assert (
        client.post("/v1/engine/kill-switch", headers={"x-api-key": "test-key"}, json=body).status_code == 400
    )


def test_unreadable_state_reads_as_blocked_not_as_an_error(client, db):
    db.execute(delete(EngineControl).where(EngineControl.key == "kill_all"))
    db.commit()
    s = status(client)
    assert s["blocked"] is True and "STATE_UNREADABLE" in s["blocked_by"]
