"""The AR team's 'Send overdue reminder template' button: the approved WhatsApp template with the client's latest
confirmed statement PDF, for a client outside the 24-hour window. Sent through Twilio by this backend; no n8n."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.context import known_client
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.approvals import company_key
from app.models import Statement
from app.outbound import OutboundDisabled
from app.security import require_service
from app.senders.twilio_whatsapp import TemplateNotSet, send_whatsapp_template
from app.services import context as svc
from app.services.statement_link import media_token
from app.services.whatsapp import template_text, template_variables

router = APIRouter(prefix="/v1", tags=["whatsapp"], dependencies=[Depends(require_service)])
STATEMENT_MAX_AGE = timedelta(days=8)


class TemplateIn(BaseModel):
    sent_by: str = Field(default="", max_length=80)


@router.post("/clients/{client_id}/whatsapp-template")
def send_template(
    client_id: str, item: TemplateIn, session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:  # fmt: skip
    client = known_client(session, settings, client_id)
    phone = "".join(ch for ch in str(client.get("phone") or "") if ch.isdigit())
    if len(phone) < 10:
        raise HTTPException(status_code=409, detail="This client has no mobile number on file.")
    now = datetime.now(UTC)
    st = session.scalar(
        select(Statement)
        .where(Statement.company_key == company_key(client_id), Statement.source != "manual")
        .order_by(Statement.confirmed_at.desc())
        .limit(1)
    )
    if st is None or (st.confirmed_at and now - st.confirmed_at > STATEMENT_MAX_AGE):
        raise HTTPException(
            status_code=409,
            detail="No statement from the last 8 days: preview and confirm one in Collection Approvals first.",
        )
    name = str(client.get("contact_person") or client.get("client_name") or "")
    if settings.whatsapp_template_media == "drive":  # temporary: template v3 reads the Drive copy through n8n
        if not st.drive_file_id:
            raise HTTPException(
                status_code=409, detail="This statement has no Google Drive copy for the template."
            )
        media = st.drive_file_id
    else:
        media = media_token(settings.service_api_key, st.id, now)
    variables = template_variables(st, name, media=media)
    try:
        out = send_whatsapp_template(settings, phone=phone, variables=variables)
    except (TemplateNotSet, OutboundDisabled) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        detail = ""
        try:
            detail = str(exc.response.json().get("message") or "")
        except ValueError:
            pass
        raise HTTPException(
            status_code=502, detail=f"Twilio refused it: {detail or exc.response.status_code}"
        ) from exc
    text = template_text(variables)
    svc.add_message(session, actor=item.sent_by or "AR", client_id=client_id, data={
        "channel": "whatsapp", "direction": "out", "body": text, "external_id": out.get("provider_id") or None,
        "invoice_numbers": list(st.invoice_numbers or []), "author": "ar", "sent_by": item.sent_by,
    })  # fmt: skip
    session.commit()
    return {
        "ok": True,
        "provider_id": out.get("provider_id", ""),
        "note": "Template sent with the statement PDF.",
    }
