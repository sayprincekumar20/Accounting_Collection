from fastapi import FastAPI

from app.api import health, records, sync
from app.config import get_settings


def check_production(settings) -> None:
    """Production refuses to start half-configured: no service key or no shared Zoho gate."""
    if settings.app_env != "production":
        return
    missing = [
        n
        for n, v in (("SERVICE_API_KEY", settings.service_api_key), ("ZOHO_GATE_URL", settings.zoho_gate_url))
        if not v.strip()
    ]
    if missing:
        raise RuntimeError(f"production needs {', '.join(missing)}")


def create_app() -> FastAPI:
    settings = get_settings()
    check_production(settings)
    app = FastAPI(title="RGF Purchases", version="0.1.0")
    app.include_router(health.router)
    app.include_router(sync.router)  # before records: /sync/status must not be read as /{module}/{id}
    app.include_router(records.router)
    return app


app = create_app()
