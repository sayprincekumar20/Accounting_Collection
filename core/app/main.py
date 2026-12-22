import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request

from app import refresh
from app.api import (
    accounts,
    agent,
    approvals,
    assistant_memory,
    audit,
    compat,
    contacts,
    context,
    conversations,
    engine,
    health,
    issues,
    logs,
    manual_contact,
    reports,
    sales_orders,
    sales_team,
    statements,
    switches,
    webhooks,
    whatsapp_api,
    zoho,
)
from app.config import get_settings
from app.engine import scheduler as engine_scheduler
from app.environment import check_environment
from app.intake import auto as auto_intake


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    tasks = []
    if settings.auto_refresh_hours > 0:
        tasks.append(asyncio.create_task(refresh.loop(settings.auto_refresh_hours)))
    if settings.auto_intake_minutes > 0:
        tasks.append(asyncio.create_task(auto_intake.loop(settings.auto_intake_minutes)))
    if settings.engine_scheduler_enabled:
        tasks.append(asyncio.create_task(engine_scheduler.loop()))
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()


def create_app() -> FastAPI:
    check_environment(get_settings())
    dev = get_settings().app_env == "dev"  # the API documentation pages are for development only
    app = FastAPI(
        lifespan=lifespan,
        title="RGF Core",
        version="0.1.0",
        docs_url="/docs" if dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if dev else None,
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    app.include_router(health.router)
    app.include_router(conversations.router)
    app.include_router(audit.router)
    app.include_router(switches.router)
    app.include_router(approvals.router)
    app.include_router(context.router)
    app.include_router(agent.router)
    app.include_router(webhooks.router)
    app.include_router(issues.router)
    app.include_router(logs.router)
    app.include_router(statements.router)
    app.include_router(accounts.router)
    app.include_router(zoho.router)
    app.include_router(contacts.router)
    app.include_router(sales_team.router)
    app.include_router(sales_orders.router)
    app.include_router(sales_orders.webhook_router)
    app.include_router(compat.router)
    app.include_router(engine.router)
    app.include_router(reports.router)
    app.include_router(whatsapp_api.router)
    app.include_router(manual_contact.router)
    app.include_router(assistant_memory.router)
    return app


app = create_app()
