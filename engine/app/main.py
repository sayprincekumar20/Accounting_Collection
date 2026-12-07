import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import batches, expiry, health, jobs, logs, requests, reviews
from app.config import get_settings
from app.logging import setup_logging


def _watch_scheduler(stop: threading.Event) -> None:
    """API process: email when the scheduler stops beating (and when it is back)."""
    from app.services.alerts import watch_service
    settings = get_settings()
    while not stop.wait(60):
        try:
            watch_service("scheduler", "Scheduler", settings)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("Scheduler watch failed")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    stop = threading.Event()
    if get_settings().app_env != "test":
        threading.Thread(target=_watch_scheduler, args=(stop,), name="scheduler-watch",
                         daemon=True).start()
    yield
    stop.set()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.sentry_dsn:
        import sentry_sdk

        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.app_env,
                        send_default_pii=False)

    app = FastAPI(title="Document Verification Engine", version="0.1.0",
                  docs_url="/docs" if settings.app_env != "prod" else None, lifespan=_lifespan)
    app.include_router(health.router)
    app.include_router(jobs.router)
    app.include_router(reviews.router)
    app.include_router(expiry.router)
    app.include_router(batches.router)
    app.include_router(logs.router)
    app.include_router(requests.router)
    app.include_router(requests.public)
    origins = [o.strip() for o in settings.dashboard_origins.split(",") if o.strip()]
    if origins:   # only when the dashboard calls the engine from the browser
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                           allow_methods=["GET", "POST", "PUT"],
                           allow_headers=["X-API-Key", "X-Reviewer", "Content-Type"])
    return app


app = create_app()
