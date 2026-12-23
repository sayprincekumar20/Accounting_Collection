import contextlib
import threading
from collections.abc import AsyncIterator

from fastapi import FastAPI

from app.api import bills, health, records, sync, webhooks
from app.bill_save import SaveProblem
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


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    stop = threading.Event()
    if get_settings().events_worker_enabled:
        from app.sync import worker

        worker.start(stop)
    if get_settings().schedule_enabled:
        from app.sync import worker

        worker.start_schedule(stop)
    yield
    stop.set()


def create_app() -> FastAPI:
    settings = get_settings()
    check_production(settings)
    app = FastAPI(title="RGF Purchases", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(
        webhooks.router
    )  # no service key: Zoho cannot send it (checked by secret or signature)
    app.include_router(sync.router)  # before records: /sync/status must not be read as /{module}/{id}
    app.include_router(bills.router)  # before records: /bills/form-options is not a record
    app.add_exception_handler(SaveProblem, bills.save_problem)
    app.include_router(records.router)
    return app


app = create_app()
