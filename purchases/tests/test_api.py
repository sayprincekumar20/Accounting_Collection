import pytest

from app.config import Settings
from app.main import check_production


def test_health_live_needs_no_key(client):
    assert client.get("/health/live", headers={"X-API-Key": ""}).json() == {"status": "ok"}


def test_health_ready_checks_the_database(client):
    body = client.get("/health/ready").json()
    assert body["database"] == "ok" and body["zoho_gate_configured"] is False


def test_sync_status_needs_the_service_key(client):
    assert client.get("/v1/purchases/sync/status", headers={"X-API-Key": "wrong"}).status_code == 401


def test_sync_status_lists_every_module_as_pending_before_any_import(client):
    body = client.get("/v1/purchases/sync/status").json()
    assert len(body["modules"]) == 14
    assert {m["import_status"] for m in body["modules"]} == {"pending"}
    assert body["zoho_gate"] == {"configured": False}


def test_production_refuses_to_start_without_the_key_or_the_gate():
    with pytest.raises(RuntimeError, match="SERVICE_API_KEY, ZOHO_GATE_URL"):
        check_production(Settings(app_env="production", service_api_key="", zoho_gate_url=""))
    check_production(Settings(app_env="production", service_api_key="k", zoho_gate_url="postgresql://x"))
