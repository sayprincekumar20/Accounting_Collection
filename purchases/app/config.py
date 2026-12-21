from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://purchases:purchases@localhost:5432/purchases_db"
    # The Finance Hub server calls this service with this key (X-API-Key). Empty = every /v1 endpoint refuses.
    service_api_key: str = ""

    # Read-only Zoho Books connection, made only for Purchases (READ scopes only, see README).
    zoho_client_id: str = ""
    zoho_client_secret: str = ""
    zoho_refresh_token: str = ""
    zoho_org_id: str = "826683343"
    zoho_accounts_url: str = "https://accounts.zoho.com"
    zoho_books_url: str = "https://www.zohoapis.com"

    # Shared Zoho rate limiter (core/docs/zoho-gate.md). Required in production: Purchases never runs without it.
    zoho_gate_url: str = ""
    zoho_gate_service: str = "purchases"
    zoho_gate_minute_limit: int = 30
    zoho_gate_day_limit: int = 800

    # Zoho Books Workflow Rule webhooks (through the Finance Hub's /v1/webhooks/zoho-books). Comma-separated: during a
    # change both the old and the new secret are accepted. Empty = every webhook is refused.
    zoho_webhook_secrets: str = ""
    # Background worker that turns queued webhook events into fresh reads from Zoho. Off until the owner turns it on.
    events_worker_enabled: bool = False
    events_worker_seconds: int = 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
