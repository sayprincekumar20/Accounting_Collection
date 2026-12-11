from datetime import datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.contacts import build_clients
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.approval_scope import approved_scope, multibranch_client_ids
from app.domain.cycle import cycle_start
from app.models import Approval, ApprovalHistory, FeatureSwitch
from app.n8n_mirror import N8nHooks, N8nTables, hooks_from_settings, tables_from_settings
from app.security import acting_user, require_service
from app.services.approvals import MirrorError, apply_approvals
from app.services.statements import statements_for_approval
from app.storage import LocalStatementStore
from app.switch_gate import require_core_or_dry_run

router = APIRouter(prefix="/v1", tags=["approvals"], dependencies=[Depends(require_service)])
SWITCH = "wave1.approvals"
STATEMENT_SWITCH = "wave2.statements"


class ApprovalItem(BaseModel):
    client_id: str = Field(min_length=1, max_length=250)
    client_name: str = Field(default="", max_length=400)
    approved: bool = False
    note: str = Field(default="", max_length=2000)
    allow_multibranch: bool = False
    # Invoice numbers unticked at approval: only the ticked ones are sent this cycle. None = no selection sent.
    excluded_invoices: list[Annotated[str, Field(max_length=80)]] | None = Field(default=None, max_length=500)
    # Per invoice: {"INV-1": {"pdf": true, "text": true, "call": false}}. Missing invoice = all three.
    invoice_plan: dict[str, dict[str, bool]] | None = None


class ApprovalRequest(BaseModel):
    items: list[ApprovalItem] = Field(min_length=1, max_length=500)
    source: str = Field(default="dashboard", max_length=40)
    # Shown with the batch report, e.g. the name of the list uploaded to the AI assistant.
    note: str = Field(default="", max_length=300)
    # Shadow mode: work out and record what would happen, change nothing.
    dry_run: bool = False


def get_n8n_tables(
    settings: Settings = Depends(get_settings), session: Session = Depends(get_session)
) -> N8nTables:
    return tables_from_settings(settings, session)


def get_n8n_hooks(settings: Settings = Depends(get_settings)) -> N8nHooks:
    return hooks_from_settings(settings)


def get_statement_store(settings: Settings = Depends(get_settings)) -> LocalStatementStore:
    return LocalStatementStore(settings.statements_dir)


@router.post("/approvals")
def post_approvals(
    body: ApprovalRequest,
    actor: str = Depends(acting_user),
    session: Session = Depends(get_session),
    n8n: N8nTables = Depends(get_n8n_tables),
    hooks: N8nHooks = Depends(get_n8n_hooks),
    settings: Settings = Depends(get_settings),
    store: LocalStatementStore = Depends(get_statement_store),
) -> dict[str, Any]:
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    items: list[dict[str, Any]] = [i.model_dump() for i in body.items]
    pdf_only: set[str] = set()
    if any(i.get("invoice_plan") or i.get("allow_multibranch") for i in items):
        day = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
        pdf_only = multibranch_client_ids(build_clients(session, settings, day))
    make = None
    stmt_switch = session.get(FeatureSwitch, STATEMENT_SWITCH)
    if stmt_switch is not None and stmt_switch.mode == "core":  # the backend makes the statement PDFs itself

        def make(rows: list[dict[str, Any]]) -> dict[str, Any]:
            return statements_for_approval(session, store, n8n, settings, rows, actor=actor)

    try:
        return apply_approvals(
            session,
            n8n,
            hooks,
            items,
            actor=actor,
            source=body.source,
            note=body.note,
            dry_run=body.dry_run,
            pdf_only_clients=pdf_only,
            make_statements=make,
        )
    except MirrorError as exc:
        raise HTTPException(
            status_code=502,
            detail={"message": str(exc), "saved_in_backend": True, "batch_id": exc.summary["batch_id"]},
        ) from exc


@router.get("/approvals")
def list_approvals(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Every company's latest approval, with the invoices Accounting unticked and its per-invoice choices."""
    rows = [
        {
            "company_key": a.company_key,
            "client_id": a.client_id,
            "client_name": a.client_name,
            "approved": a.approved,
            "approved_by": a.approved_by,
            "approved_at": a.approved_at.isoformat(),
            "note": a.note,
            "allow_multibranch": a.allow_multibranch,
            "excluded_invoices": a.excluded_invoices or [],
            "invoice_plan": a.invoice_plan or {},
        }
        for a in session.scalars(select(Approval).order_by(Approval.approved_at.desc()))
    ]
    return {"approvals": rows, "count": len(rows)}


@router.get("/approvals/scope")
def approval_scope(
    client_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """What the agents may do for this client now: only the invoices Accounting approved this cycle, with the
    channels it allowed for each. An agent that replies, texts or calls must ask this first. Read-only."""
    day = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    clients = build_clients(session, settings, day)
    client = next((c for c in clients if c["client_id"] == client_id), None)
    if client is None:
        raise HTTPException(status_code=404, detail="client not found among the collectible clients")
    key = client_id.split("___")[0].strip().lower()
    row = session.get(Approval, key)
    approval = (
        {
            "approved": row.approved,
            "approved_at": row.approved_at,
            "approved_by": row.approved_by,
            "excluded_invoices": row.excluded_invoices or [],
            "invoice_plan": row.invoice_plan or {},
            "allow_multibranch": row.allow_multibranch,
        }
        if row
        else None
    )
    past = [_history_row(h) for h in _history(session, key, 8)]
    return approved_scope(
        client,
        approval,
        cycle_start=cycle_start(),
        multibranch=client_id in multibranch_client_ids(clients),
        history=past,
    )


def _history(session: Session, company_key: str, limit: int) -> list[ApprovalHistory]:
    return list(
        session.scalars(
            select(ApprovalHistory)
            .where(ApprovalHistory.company_key == company_key)
            .order_by(ApprovalHistory.approved_at.desc(), ApprovalHistory.id.desc())
            .limit(limit)
        )
    )


def _history_row(h: ApprovalHistory) -> dict[str, Any]:
    return {
        "cycle_start": h.cycle_start,
        "approved": h.approved,
        "approved_by": h.approved_by,
        "approved_at": h.approved_at,
        "excluded_invoices": h.excluded_invoices or [],
        "invoice_plan": h.invoice_plan or {},
        "invoices": h.invoices or [],
        "note": h.note,
        "source": h.source,
    }


@router.get("/approvals/history")
def approval_history(
    client_id: str, limit: int = 20, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Past approvals of one company, newest first: who approved which invoices in which weekly cycle."""
    key = client_id.split("___")[0].strip().lower()
    rows = [
        {
            **_history_row(h),
            "cycle_start": h.cycle_start.isoformat(),
            "approved_at": h.approved_at.isoformat(),
        }
        for h in _history(session, key, max(1, min(limit, 100)))
    ]
    return {"company_key": key, "count": len(rows), "history": rows}
