"""Staging and production must never be mixable: different names on the shared network, different volumes, and a
start-up guard that refuses an unsafe combination."""

from pathlib import Path

import pytest
import yaml

from app.config import Settings
from app.environment import EnvironmentError_, check_environment

CORE = Path(__file__).resolve().parent.parent
STAGING = yaml.safe_load((CORE / "docker-compose.dokploy.yml").read_text(encoding="utf-8"))
PRODUCTION_FILE = CORE / "docker-compose.production.yml"


@pytest.fixture(scope="module")
def production():
    return yaml.safe_load(PRODUCTION_FILE.read_text(encoding="utf-8"))


def aliases(compose):
    out = set()
    for service in compose["services"].values():
        nets = service.get("networks") or {}
        for net in nets.values() if isinstance(nets, dict) else []:
            out.update((net or {}).get("aliases", []))
    return out


def test_the_two_deployments_share_no_network_name_and_no_volume_name(production):
    assert aliases(STAGING) and aliases(production)
    assert aliases(STAGING).isdisjoint(aliases(production))
    assert set(STAGING["volumes"]).isdisjoint(set(production["volumes"]))


def test_production_has_its_own_database_host_and_is_not_published_to_the_internet(production):
    assert "rgf-core-prod-postgres" in production["x-core"]["environment"]["DATABASE_URL"]
    assert production["x-core"]["environment"]["APP_ENV"] == "production"
    for name, service in production["services"].items():
        assert "ports" not in service, name
        assert not any("traefik" in str(label) for label in service.get("labels", [])), name


def test_production_starts_locked_and_unlocking_is_a_deliberate_setting(production):
    value = str(production["x-core"]["environment"]["OUTBOUND_ENABLED"])
    assert value == "${OUTBOUND_ENABLED:-false}"
    assert STAGING["x-core"]["environment"]["OUTBOUND_ENABLED"] == "false"


def test_staging_that_is_unlocked_refuses_to_start():
    with pytest.raises(EnvironmentError_, match="staging"):
        check_environment(Settings(app_env="staging", outbound_enabled=True, service_api_key="k"))


def test_production_without_a_service_key_refuses_to_start():
    with pytest.raises(EnvironmentError_, match="SERVICE_API_KEY"):
        check_environment(Settings(app_env="production", service_api_key=""))


def test_safe_combinations_start():
    check_environment(Settings(app_env="staging", outbound_enabled=False, service_api_key="k"))
    check_environment(Settings(app_env="production", outbound_enabled=False, service_api_key="k"))
    check_environment(Settings(app_env="production", outbound_enabled=True, service_api_key="k"))
    check_environment(Settings(app_env="dev"))


def test_production_must_not_use_the_staging_database_or_a_test_account_host():
    with pytest.raises(EnvironmentError_, match="staging database"):
        check_environment(
            Settings(
                app_env="production",
                service_api_key="k",
                database_url="postgresql+psycopg://core:x@rgf-core-postgres:5432/core",
            )  # fmt: skip
        )
