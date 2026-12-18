"""Receivers for the channel providers (SMS and Viber gateway, WhatsApp, voice). Each checks the provider's own secret or
signature (they cannot send our service key). Receiving only: replies become DRAFTS, nothing is sent or called."""

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.agent import voice
from app.agent.inbound import process_inbound
from app.config import Settings, get_settings
from app.db import get_engine, get_session
from app.domain.approval_scope import multibranch_client_ids
from app.domain.cycle import manila_today
from app.domain.test_account import with_test_account
from app.engine.callbacks import handle_callback, notice_assistant
from app.engine.delivery import apply_receipt
from app.intake.channels import (
    parse_sms_event,
    parse_whatsapp_form,
    secret_ok,
    whatsapp_signature_ok,
)
from app.intake.media import read_attachment
from app.intake.receipts import parse_telerivet_status, parse_twilio_status
from app.intake.telerivet import TelerivetReader
from app.senders.dispatch import dispatch

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])
log = logging.getLogger("rgf.webhooks")


def viber_allowed(settings: Settings, parsed: dict[str, Any], reader: Any = None) -> bool:
    """Viber replies from all clients arrive together; only contacts in the accounting group are ours.
    Without the Telerivet key the answer is no (a wrong draft is worse than a missed one that the AR team can still see)."""
    if parsed.get("channel") != "viber":
        return True
    if reader is None:
        if not settings.telerivet_api_key:
            log.error("viber message ignored: TELERIVET_API_KEY is not set")
            return False
        reader = TelerivetReader(settings.telerivet_api_key, settings.telerivet_viber_project_id)
    return reader.in_group(
        settings.ar_viber_group_id, contact_id=parsed.get("contact_id", ""), phone=parsed["phone"]
    )


def get_inbound_runner(settings: Settings = Depends(get_settings)) -> Any:
    """Runs one parsed inbound message in the background with its own database session."""

    def run(parsed: dict[str, Any]) -> None:
        try:
            from langchain_openai import ChatOpenAI

            from app.api.contacts import build_clients
            from app.zoho_client import ZohoClient

            if not settings.openai_api_key:
                log.error("inbound %s ignored: OPENAI_API_KEY is not set", parsed["channel"])
                return
            with Session(get_engine()) as session:
                clients = build_clients(session, settings, manila_today())
                clients = with_test_account(clients, settings.app_env, settings.test_account_phone)
                multi = multibranch_client_ids(clients)
                for c in clients:
                    c["_multibranch"] = c["client_id"] in multi
                model = ChatOpenAI(model=settings.openai_model, api_key=settings.openai_api_key, timeout=60)
                out = process_inbound(
                    session,
                    parsed=parsed,
                    clients=clients,
                    zoho=ZohoClient(settings),
                    model=model,
                    allow=lambda p: viber_allowed(settings, p),
                    send=lambda ch, to, text: dispatch(ch, to, text, settings=settings),
                    read_media=lambda url: read_attachment(
                        url,
                        account_sid=settings.twilio_account_sid,
                        auth_token=settings.whatsapp_auth_token,
                        model=model,
                    ),
                )
                log.info("inbound %s: %s", parsed["channel"], out.get("result"))
        except Exception:  # a background failure must never reach the provider
            log.exception("inbound %s failed", parsed.get("channel"))

    return run


def get_voice_model(settings: Settings = Depends(get_settings)) -> Any:
    if not settings.openai_api_key:
        return None
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=settings.openai_model, api_key=settings.openai_api_key, timeout=60)


async def _gateway_body(request: Request) -> dict[str, Any]:
    """The gateway posts JSON or URL-encoded form fields, depending on how its webhook service is set up."""
    if "json" in request.headers.get("content-type", "").lower() or not request.headers.get("content-type"):
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="JSON body expected") from None
        return body if isinstance(body, dict) else {}
    return {k: str(v) for k, v in (await request.form()).items()}


@router.post("/sms")
async def sms_webhook(
    request: Request, background: BackgroundTasks, settings: Settings = Depends(get_settings),
    runner: Any = Depends(get_inbound_runner), session: Session = Depends(get_session),
) -> JSONResponse:  # fmt: skip
    """SMS gateway events: 'incoming_message' (SMS and Viber replies; answers at once, the draft is made in the background)
    and 'send_status' (delivery receipts, applied at once)."""
    body = await _gateway_body(request)
    if not secret_ok(body.get("secret"), settings.sms_webhook_secrets):
        raise HTTPException(status_code=403, detail="Invalid secret")
    receipt = parse_telerivet_status(body)
    if receipt:
        apply_receipt(
            session,
            settings,
            receipt["provider_message_id"],
            receipt["status"],
            datetime.now(UTC),
            receipt["reason"],
        )
        return JSONResponse({"messages": []})
    parsed = parse_sms_event(
        body, viber_route_id=settings.sms_viber_route_id, own_number=settings.sms_own_number
    )
    if parsed:
        background.add_task(runner, parsed)
    return JSONResponse({"messages": []})


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request, background: BackgroundTasks, settings: Settings = Depends(get_settings),
    runner: Any = Depends(get_inbound_runner),
) -> Response:  # fmt: skip
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = settings.public_base_url.rstrip("/") + request.url.path
    if not whatsapp_signature_ok(
        settings.whatsapp_auth_token, url, form, request.headers.get("x-twilio-signature", "")
    ):
        raise HTTPException(status_code=403, detail="Invalid signature")
    parsed = parse_whatsapp_form(form)
    if parsed:
        background.add_task(runner, parsed)
    return Response(content="<Response/>", media_type="text/xml")


@router.post("/whatsapp/status")
async def whatsapp_status_webhook(
    request: Request, settings: Settings = Depends(get_settings), session: Session = Depends(get_session)
) -> Response:
    """WhatsApp (Twilio) status callbacks: delivered / failed receipts for messages we sent."""
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = settings.public_base_url.rstrip("/") + request.url.path
    if not whatsapp_signature_ok(
        settings.whatsapp_auth_token, url, form, request.headers.get("x-twilio-signature", "")
    ):
        raise HTTPException(status_code=403, detail="Invalid signature")
    receipt = parse_twilio_status(form)
    if receipt:
        apply_receipt(
            session,
            settings,
            receipt["provider_message_id"],
            receipt["status"],
            datetime.now(UTC),
            receipt["reason"],
        )
    return Response(content="<Response/>", media_type="text/xml")


def _voice_secret(request: Request, settings: Settings) -> None:
    if not secret_ok(request.headers.get("x-vapi-secret"), settings.voice_webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid secret")


async def _tool_request(request: Request, settings: Settings) -> tuple[dict[str, Any], str, dict[str, Any]]:
    _voice_secret(request, settings)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON body expected") from None
    tc = voice.tool_call(body)
    vars_ = (
        ((body.get("message") or {}).get("call") or {})
        .get("assistantOverrides", {})
        .get("variableValues", {})
    )
    client_id = (
        request.query_params.get("client_id") or tc["args"].get("client_id") or vars_.get("client_id") or ""
    )
    if not client_id:
        raise HTTPException(status_code=400, detail="client_id is required")
    return tc, str(client_id), vars_


@router.post("/voice/tool/record-promise")
async def voice_record_promise(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    tc, client_id, vars_ = await _tool_request(request, settings)
    return voice.record_promise_tool(
        session, client_id=client_id, tc=tc, client_name=str(vars_.get("client_name") or "")
    )


@router.post("/voice/tool/notify-ar")
async def voice_notify_ar(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    tc, client_id, vars_ = await _tool_request(request, settings)
    return voice.notify_tool(
        session, client_id=client_id, client_name=str(vars_.get("client_name") or ""), tc=tc
    )


@router.post("/voice/tool/flag-account")
async def voice_flag_account(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    tc, client_id, vars_ = await _tool_request(request, settings)
    return voice.flag_tool(
        session, client_id=client_id, tc=tc, client_name=str(vars_.get("client_name") or "")
    )


def _latest_statement(session: Session, settings: Settings, client_id: str) -> tuple[str, bytes] | None:
    """The newest confirmed statement PDF of this client (as the call knows it: old client id or group key)."""
    from sqlalchemy import or_, select

    from app.models import ReminderQueue, Statement
    from app.services.statement_pdf import statement_filename
    from app.storage import LocalStatementStore

    sid = session.scalar(
        select(ReminderQueue.statement_id)
        .where(or_(ReminderQueue.old_client_id == client_id, ReminderQueue.group_key == client_id))
        .where(ReminderQueue.statement_id.is_not(None))
        .order_by(ReminderQueue.id.desc())
        .limit(1)
    )
    st = session.get(Statement, sid) if sid else None
    if st is None:
        st = session.scalar(
            select(Statement).where(Statement.client_id == client_id).order_by(Statement.id.desc()).limit(1)
        )
    if st is None:
        return None
    return statement_filename(st.client_name, st.as_of), LocalStatementStore(settings.statements_dir).read(
        st.file_key
    )


@router.post("/voice/tool/send-statement-email")
async def voice_send_statement_email(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    _voice_secret(request, settings)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON body expected") from None
    return _run_tool("statement", request, session, settings, body)


@router.post("/voice/end-of-call")
async def voice_end_of_call(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
    model: Any = Depends(get_voice_model),
) -> dict[str, Any]:  # fmt: skip
    _voice_secret(request, settings)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON body expected") from None
    if (body.get("message") or {}).get(
        "type"
    ) == "tool-calls":  # tools that use the assistant's own server URL
        return _run_tool(_tool_kind(body), request, session, settings, body)
    return voice.end_of_call(session, model=model, body=body)


def _tool_kind(body: dict[str, Any]) -> str:
    """Which of Grace's tools a tool-calls message is for, by the function name the assistant uses."""
    msg = body.get("message") or {}
    call = ((msg.get("toolCallList") or msg.get("toolCalls") or [{}]) or [{}])[0]
    name = str((call.get("function") or {}).get("name") or "").lower()
    for kind, words in (("statement", ("statement", "email")), ("promise", ("promise",)),
                        ("notify", ("notify", "ar_team", "escalat", "handoff")), ("flag", ("flag",))):  # fmt: skip
        if any(w in name for w in words):
            return kind
    return "unknown"


def _run_tool(
    kind: str, request: Request, session: Session, settings: Settings, body: dict[str, Any]
) -> dict[str, Any]:
    tc = voice.tool_call(body)
    vars_ = (
        ((body.get("message") or {}).get("call") or {})
        .get("assistantOverrides", {})
        .get("variableValues", {})
    )
    client_id = str(
        request.query_params.get("client_id") or tc["args"].get("client_id") or vars_.get("client_id") or ""
    )
    name = str(vars_.get("client_name") or "")
    if kind == "unknown" or not client_id:
        return voice.result(tc["toolCallId"], "That could not be done here. Tell the customer the accounts team will "
                            "follow up, then call notify_ar_team.")  # fmt: skip
    if kind == "promise":
        return voice.record_promise_tool(session, client_id=client_id, tc=tc, client_name=name)
    if kind == "notify":
        return voice.notify_tool(session, client_id=client_id, client_name=name, tc=tc)
    if kind == "flag":
        return voice.flag_tool(session, client_id=client_id, tc=tc, client_name=name)
    from app.senders.gmail_send import send_email

    return voice.send_statement_tool(
        session, client_id=client_id, tc=tc,
        load=lambda cid: _latest_statement(session, settings, cid),
        send=lambda to, fname, data: send_email(
            settings, to=to, subject="Statement of account - Rare Global Food",
            text="Good day. As requested on our call, attached is your statement of account. Thank you.",
            attachment=(fname, data), reply=False,
        ),
    )  # fmt: skip


@router.post("/voice/callback")
async def voice_callback(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Vapi's server URL for Grace's AR number: a caller hears the outgoing-only notice (assistant-request), an AR client
    gets the thank-you SMS, and the call shows in To do -> Calls."""
    _voice_secret(request, settings)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON body expected") from None
    msg = body.get("message") or {}
    if msg.get("type") != "assistant-request":
        return {}
    from app.api.contacts import build_clients

    call = msg.get("call") or {}
    clients = with_test_account(
        build_clients(session, settings, manila_today()), settings.app_env, settings.test_account_phone
    )
    out = handle_callback(
        session, settings, phone_raw=(call.get("customer") or {}).get("number"), call_id=str(call.get("id") or ""),
        clients=clients, now=datetime.now(UTC), dry_run=bool(body.get("dryRun")),
        send=lambda ch, to, text: dispatch(ch, to, text, settings=settings),
    )  # fmt: skip
    return notice_assistant(known=out["known"])


@router.post("/voice/ar-callback")
async def voice_ar_callback(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """RGF Voice - PH call-backs go to the Sales callback router (n8n, owned by Sales). It speaks the outgoing-only notice
    and hands callers who are not sales leads here, as {phone, callId, dryRun}. An AR client gets the thank-you SMS (once
    per 6 hours) and every caller shows in To do -> Calls (Prince, 18 Dec 2026)."""
    if not settings.ar_callback_secret or not secret_ok(
        request.headers.get("x-callback-secret"), settings.ar_callback_secret
    ):
        raise HTTPException(status_code=403, detail="Invalid secret")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON body expected") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON object expected")
    from app.api.contacts import build_clients

    clients = with_test_account(
        build_clients(session, settings, manila_today()), settings.app_env, settings.test_account_phone
    )
    out = handle_callback(
        session, settings, phone_raw=body.get("phone"), call_id=str(body.get("callId") or "")[:80], clients=clients,
        now=datetime.now(UTC), dry_run=bool(body.get("dryRun")),
        send=lambda ch, to, text: dispatch(ch, to, text, settings=settings),
    )  # fmt: skip
    return {"result": out["result"]}


@router.get("/media/statement/{statement_id}")
def statement_media(
    statement_id: int, exp: int, sig: str, session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:  # fmt: skip
    """The statement PDF for WhatsApp's provider to fetch while it builds the message. Signed, one statement, short-lived."""
    from app.models import Statement
    from app.services.statement_link import verify
    from app.storage import LocalStatementStore

    if not verify(settings.service_api_key, statement_id, exp, sig, datetime.now(UTC)):
        raise HTTPException(status_code=403, detail="Link expired or invalid")
    st = session.get(Statement, statement_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    return Response(
        LocalStatementStore(settings.statements_dir).read(st.file_key), media_type="application/pdf"
    )


@router.get("/media/wa/{token}")
def whatsapp_template_media(
    token: str, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> Response:
    """The statement PDF for an approved WhatsApp template, whose media URL ends with this one signed token."""
    from app.models import Statement
    from app.services.statement_link import read_media_token
    from app.storage import LocalStatementStore

    statement_id = read_media_token(settings.service_api_key, token, datetime.now(UTC))
    if statement_id is None:
        raise HTTPException(status_code=403, detail="Link expired or invalid")
    st = session.get(Statement, statement_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    return Response(
        LocalStatementStore(settings.statements_dir).read(st.file_key), media_type="application/pdf"
    )
