"""The staging deployment must be safe by construction: it cannot send, and nothing outside can reach it."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.dokploy.yml"


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_the_outbound_lock_is_fixed_in_the_compose_file_and_cannot_be_overridden_from_dokploy(compose):
    env = compose["x-core"]["environment"]
    assert (
        env["OUTBOUND_ENABLED"] == "false"
    )  # a literal: values in Dokploy's Environment tab do not override it
    for name in ("migrate", "api"):
        assert compose["services"][name]["environment"]["OUTBOUND_ENABLED"] == "false"


def test_nothing_is_published_to_the_internet_and_the_database_is_internal(compose):
    for name, service in compose["services"].items():
        assert "ports" not in service, f"{name} publishes a port"
        assert not any("traefik" in str(label) for label in service.get("labels", [])), (
            f"{name} has a public address"
        )
    assert set(compose["services"]["postgres"]["networks"]) == {"default"}


def test_the_api_is_reachable_only_inside_the_docker_network_under_a_fixed_name(compose):
    assert compose["services"]["api"]["networks"]["dokploy-network"]["aliases"] == ["rgf-core-api"]


def test_passwords_come_from_dokploy_not_from_the_file(compose):
    text = COMPOSE.read_text(encoding="utf-8")
    assert "${CORE_POSTGRES_PASSWORD:?set CORE_POSTGRES_PASSWORD}" in text
    assert (
        "SERVICE_API_KEY" not in text and "N8N_API_KEY" not in text
    )  # these arrive through the .env file only


def test_migrations_run_once_before_the_api_starts(compose):
    assert (
        compose["services"]["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    )
    assert compose["services"]["migrate"]["command"] == ["alembic", "upgrade", "head"]


@pytest.mark.parametrize("env,expected", [("dev", 200), ("staging", 404), ("production", 404)])
def test_the_api_documentation_pages_exist_only_in_development(db, monkeypatch, env, expected):
    monkeypatch.setenv("APP_ENV", env)
    get_settings.cache_clear()
    try:
        client = TestClient(create_app())
        assert client.get("/docs").status_code == expected
        assert client.get("/openapi.json").status_code == expected
        assert client.get("/health/live").status_code == 200  # the health check is always there
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
