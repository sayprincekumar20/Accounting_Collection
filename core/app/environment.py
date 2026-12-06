"""Start-up guard: refuse combinations that would let staging act like production or production run unprotected."""

from app.config import Settings

STAGING_DB_HOST = "rgf-core-postgres"


class EnvironmentError_(RuntimeError):
    pass


def check_environment(s: Settings) -> None:
    if s.app_env == "staging" and s.outbound_enabled:
        raise EnvironmentError_("staging must never have OUTBOUND_ENABLED on: refusing to start")
    if s.app_env == "production":
        if not s.service_api_key:
            raise EnvironmentError_("production needs SERVICE_API_KEY: refusing to start")
        if f"@{STAGING_DB_HOST}:" in s.database_url:
            raise EnvironmentError_("production is pointing at the staging database: refusing to start")
