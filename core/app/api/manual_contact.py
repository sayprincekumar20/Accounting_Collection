"""Clients -> Contact: AR texts or calls one client by hand, and cancels a wrong promise (Prince, 15 Dec 2026)."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import audit
from app.client_tables import ClientTables, client_tables
from app.config import Settings, get_settings
from app.db import get_session
from app.engine.delivery import ProviderSender, Sender
from app.engine.voice import Caller, ProviderCaller
from app.models import Promise
from app.security import acting_user, require_service
from app.services import manual_contact as svc
from app.storage import LocalStatementStore

router = APIRouter(prefix="/v1", tags=["manual-contact"], dependencies=[Depends(require_service)])


def get_manual_tables(
    settings: Settings = Depends(get_settings), session: Session = Depends(get_session)
) -> ClientTables:
    return client_tables(settings, session)


def get_manual_store(settings: Settings = Depends(get_settings)) -> LocalStatementStore:
    return LocalStatementStore(settings.statements_dir)


def get_manual_sender(settings: Settings = Depends(get_settings)) -> Sender:
    return ProviderSender(settings)


def get_manual_caller(settings: Settings = Depends(get_settings)) -> Caller | None:
    return ProviderCaller(settings)


class PreviewIn(BaseModel):
    excluded_invoices: list[str] = Field(default_factory=list, max_length=2000)


class SendIn(PreviewIn):
    channel: str = Field(pattern="^(sms|viber|whatsapp|email|voice)$")
    confirm_warnings: bool = False


def _refused(exc: svc.ManualRefused) -> HTTPException:
    status = 404 if exc.code == "NOT_FOUND" else 409
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc), **exc.detail})


@router.post("/clients/{client_id}/manual-contact/preview")
def manual_preview(
    client_id: str,
    body: PreviewIn,
    session: Session = Depends(get_session),
    tables: ClientTables = Depends(get_manual_tables),
) -> dict[str, Any]:
    """What AR reviews before a manual text or call. Sends nothing."""
    try:
        return svc.preview(session, tables, client_id, body.excluded_invoices, datetime.now(UTC))
    except svc.ManualRefused as exc:
        raise _refused(exc) from exc


@router.post("/clients/{client_id}/manual-contact")
def manual_send(
    client_id: str,
    body: SendIn,
    actor: str = Depends(acting_user),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tables: ClientTables = Depends(get_manual_tables),
    store: LocalStatementStore = Depends(get_manual_store),
    sender: Sender = Depends(get_manual_sender),
    caller: Caller | None = Depends(get_manual_caller),
) -> dict[str, Any]:
    """One manual text, or one Grace call, to this client now. The X-Acting-User is the AR person who sends it."""
    try:
        return svc.send(
            session, settings, tables, store, client_id=client_id, channel=body.channel,
            excluded=body.excluded_invoices, requested_by=actor, confirmed_warnings=body.confirm_warnings,
            sender=sender, caller=caller,
        )  # fmt: skip
    except svc.ManualRefused as exc:
        raise _refused(exc) from exc
    except Exception as exc:  # anything else: AR sees the reason instead of a bare "500"
        session.rollback()
        raise HTTPException(
            status_code=500, detail={"code": "ERROR", "message": f"Not sent: {exc}"[:300]}
        ) from exc


@router.post("/promises/{promise_id}/cancel")
def cancel_promise(
    promise_id: int, actor: str = Depends(acting_user), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """AR cancels a wrong or test promise: it stays in the history as cancelled and no longer pauses reminders."""
    p = session.get(Promise, promise_id)
    if p is None:
        raise HTTPException(status_code=404, detail="no such promise")
    if p.status != "open":
        raise HTTPException(status_code=409, detail=f"this promise is already {p.status}")
    p.status = "cancelled"
    audit.record(
        session, actor=actor, action="promise.cancelled", subject_type="client", subject_id=p.client_id,
        detail={"promise_id": p.id, "promise_date": p.promise_date.isoformat(), "reason": p.reason},
    )  # fmt: skip
    session.commit()
    return {"id": p.id, "status": p.status}
