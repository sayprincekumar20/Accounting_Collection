"""Statement preview and confirmation. Nothing here sends a message: it draws, stores and reads PDFs."""

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.approvals import get_client_tables
from app.client_tables import ClientTables
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.cycle import WEEKEND, cycle_start
from app.models import ReminderAttempt, ReminderQueue, Statement
from app.security import acting_user, require_service
from app.services.statement_pdf import statement_filename
from app.services.statements import (
    ClientNotFound,
    StatementChanged,
    confirm_statement,
    current_statement,
    preview_pdf,
)
from app.storage import LocalStatementStore
from app.switch_gate import require_core_or_dry_run

router = APIRouter(prefix="/v1", tags=["statements"], dependencies=[Depends(require_service)])
SWITCH = "wave2.statements"


class StatementRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=250)
    # Invoice numbers unticked in Collection Approvals: they are left out of the statement.
    excluded_invoices: list[str] = Field(default_factory=list, max_length=500)


class ConfirmRequest(StatementRequest):
    # The hash returned with the preview: confirm exactly what was looked at.
    expected_hash: str | None = Field(default=None, max_length=64)


def get_store(settings: Settings = Depends(get_settings)) -> LocalStatementStore:
    return LocalStatementStore(settings.statements_dir)


def _dump(s: Statement) -> dict[str, Any]:
    return {
        "id": s.id, "client_id": s.client_id, "client_name": s.client_name, "version": s.version, "content_hash": s.content_hash,
        "invoice_numbers": s.invoice_numbers, "overdue": s.overdue, "current": s.current, "total": s.total, "as_of": s.as_of,
        "confirmed_by": s.confirmed_by, "confirmed_at": s.confirmed_at.isoformat(), "source": s.source,
        "drive_file_id": s.drive_file_id,
    }  # fmt: skip


def _data(n8n: ClientTables, body: StatementRequest) -> dict[str, Any]:
    try:
        return current_statement(n8n, body.client_id, body.excluded_invoices)
    except ClientNotFound as exc:
        raise HTTPException(status_code=404, detail="Client not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/statements/preview")
def preview(
    body: StatementRequest, _actor: str = Depends(acting_user), n8n: ClientTables = Depends(get_client_tables)
) -> Response:
    """The statement as the client would receive it, with a PREVIEW watermark. Nothing is saved anywhere."""
    data = _data(n8n, body)
    return Response(
        content=preview_pdf(data), media_type="application/pdf",
        headers={"X-Content-Hash": data["content_hash"], "Content-Disposition": f'inline; filename="{statement_filename(data["client_name"], data["as_of"])}"', "X-File-Name": quote(statement_filename(data["client_name"], data["as_of"])), "Cache-Control": "no-store"},
    )  # fmt: skip


@router.post("/statements/confirm")
def confirm(
    body: ConfirmRequest,
    actor: str = Depends(acting_user),
    session: Session = Depends(get_session),
    n8n: ClientTables = Depends(get_client_tables),
    store: LocalStatementStore = Depends(get_store),
) -> dict[str, Any]:
    require_core_or_dry_run(session, SWITCH, False)
    data = _data(n8n, body)
    try:
        row, created = confirm_statement(
            session, store, data, client_id=body.client_id, actor=actor, expected_hash=body.expected_hash
        )
    except StatementChanged as exc:
        raise HTTPException(
            status_code=409, detail={"message": str(exc), "content_hash": data["content_hash"]}
        ) from exc
    return {"ok": True, "created": created, **_dump(row)}


@router.get("/statements/latest")
def latest(
    client_ids: str = Query(default="", max_length=20000), session: Session = Depends(get_session)
) -> dict[str, list[dict[str, Any]]]:
    """The latest confirmed statement of each client (optionally only the given comma-separated client ids)."""
    wanted = [c for c in client_ids.split(",") if c]
    # Manual PDFs (Clients -> Contact) are not what the automation sends: never shown as current or previous here.
    stmt = (
        select(Statement)
        .where(Statement.source != "manual")
        .order_by(Statement.client_id, Statement.version.desc())
    )
    if wanted:
        stmt = stmt.where(Statement.client_id.in_(wanted))
    # "Previous" = the last PDF approved before this week (this week's approvals count from the Saturday before), so
    # Accounting sees what last week's texts and calls carried next to the current one (Prince, 14 Dec).
    week = cycle_start() - WEEKEND
    latest_of: dict[str, Statement] = {}
    previous_of: dict[str, Statement] = {}
    for row in session.scalars(stmt):
        latest_of.setdefault(row.client_id, row)
        if row.confirmed_at < week:
            previous_of.setdefault(row.client_id, row)
    items = []
    for client_id, row in latest_of.items():
        before = previous_of.get(client_id)
        items.append(_dump(row) | {"previous": _dump(before) if before else None})
    return {"items": items}


@router.get("/statements/received")
def received(session: Session = Depends(get_session)) -> dict[str, list[dict[str, Any]]]:
    """The latest statement each customer really received: attached to a reminder that was sent (not a dry run), newest
    send per company. A statement that was only built is not listed."""
    rows = session.execute(
        select(Statement, ReminderAttempt)
        .join(ReminderQueue, ReminderQueue.statement_id == Statement.id)
        .join(ReminderAttempt, ReminderAttempt.queue_id == ReminderQueue.id)
        .where(ReminderAttempt.dry_run.is_(False), ReminderAttempt.outcome == "SENT")
        .order_by(ReminderAttempt.started_at.desc())
    ).all()
    seen: set[str] = set()
    items = []
    for st, att in rows:
        if st.company_key in seen:
            continue
        seen.add(st.company_key)
        sent = att.finished_at or att.started_at
        items.append({**_dump(st), "channel": att.channel, "sent_at": sent.isoformat()})
    return {"items": items}


@router.get("/statements")
def versions(
    client_id: str = Query(min_length=1, max_length=250), session: Session = Depends(get_session)
) -> dict[str, list[dict[str, Any]]]:
    rows = session.scalars(
        select(Statement).where(Statement.client_id == client_id).order_by(Statement.version.desc())
    ).all()
    return {"items": [_dump(r) for r in rows]}


@router.get("/statements/{statement_id}/file")
def file(
    statement_id: int,
    session: Session = Depends(get_session),
    store: LocalStatementStore = Depends(get_store),
) -> Response:
    row = session.get(Statement, statement_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    name = statement_filename(row.client_name, row.as_of)
    return Response(
        content=store.read(row.file_key),
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
            "X-File-Name": quote(name),
        },
    )
