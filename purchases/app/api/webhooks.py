"""Zoho Books Workflow Rule webhooks, relayed untouched by the Finance Hub (/v1/webhooks/zoho-books).

The webhook is stored in the queue (pur_events) and answered at once. When Zoho sends the whole record (the Workflow
Rule's Default Payload: the same fields as the API's answer, lines included), the events worker saves that record and
makes no Zoho call (Prince, 22 Dec 2026: Workflow Rules first, fewer API calls). A small or partial body is only a
signal: the record is then read from Zoho. Only authenticated webhooks are ever stored (token or signature below).

Accepted when EITHER
- header `x-purchases-webhook-token` equals one of ZOHO_WEBHOOK_SECRETS (set as a custom header on the webhook), or
- Zoho's `X-Zoho-Webhook-Signature` (HMAC-SHA256 with the webhook's secret) matches.
Anything else: 401, nothing stored.
"""

import base64
import hashlib
import hmac
import json
import re
import threading
import time
from collections import deque
from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.sync.common import scrub
from app.sync.events import enqueue
from app.sync.single import SINGLE_KEY, full_record
from app.sync.specs import SPECS

router = APIRouter(prefix="/v1/purchases/webhooks", tags=["webhooks"])
ID = re.compile(r"^[0-9A-Za-z_-]{1,40}$")
MAX_BODY = 2_000_000  # a bill with many lines is large; the Finance Hub also forwards up to 2 MB
PER_MINUTE = 300


class Limiter:
    def __init__(self, per_minute: int = PER_MINUTE):
        self.per_minute, self.stamps, self.lock = per_minute, deque(), threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            now = time.monotonic()
            while self.stamps and now - self.stamps[0] > 60:
                self.stamps.popleft()
            if len(self.stamps) >= self.per_minute:
                return False
            self.stamps.append(now)
            return True


LIMIT = Limiter()


def secrets_of(settings: Settings) -> list[str]:
    return [s.strip() for s in settings.zoho_webhook_secrets.split(",") if s.strip()]


def _flat(params: dict[str, Any]) -> str:
    return "".join(
        f"{k}{v if isinstance(v, str) else json.dumps(v, separators=(',', ':'))}"
        for k, v in sorted(params.items())
    )


def signature_ok(sig: str, params: dict[str, Any], raw: str, secrets: list[str]) -> bool:
    """Zoho's help page describes: sorted key+value pairs (query and body), raw JSON appended, HMAC-SHA256 with the
    secret; its samples print base64. The page is not fully consistent, so the few documented variants are tried."""
    flat = _flat(params)
    candidates = {flat, flat + raw, raw}
    for secret in secrets:
        for msg in candidates:
            digest = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()
            for expected in (base64.b64encode(digest).decode(), digest.hex()):
                if hmac.compare_digest(expected, sig.strip()):
                    return True
    return False


def parse(raw: bytes, content_type: str, query: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(params used for the event, params used for the signature)."""
    text = raw.decode("utf-8", errors="replace")
    body: dict[str, Any] = {}
    if "json" in content_type or text.strip().startswith("{"):
        try:
            loaded = json.loads(text or "{}")
            body = loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            body = {}
    elif text:
        body = dict(parse_qsl(text, keep_blank_values=True))
    return {**query, **body}, {**query, **body}


def _carries_an_id(params: dict[str, Any]) -> bool:
    """Does the body name a record at all (an id at the top, or an object with any *_id)?"""
    if params.get("id"):
        return True
    for k, v in params.items():
        if k.endswith("_id") and v:
            return True
        if isinstance(v, dict) and any(kk.endswith("_id") and vv for kk, vv in v.items()):
            return True
    return False


@router.post("/zoho-books")
async def zoho_books(
    request: Request, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    secrets = secrets_of(settings)
    if not secrets:
        raise HTTPException(status_code=503, detail="webhooks are not configured")
    if not LIMIT.allow():
        raise HTTPException(status_code=429, detail="too many webhooks")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status_code=413, detail="too large")
    params, signed = parse(raw, request.headers.get("content-type", ""), dict(request.query_params))
    if not _carries_an_id(params):
        # Zoho checks the URL when a webhook is saved, with a test request that names no record. Answer OK and
        # store nothing, signed or not: there is nothing to read or queue.
        return {"accepted": False, "test": True}
    token = request.headers.get("x-purchases-webhook-token", "")
    sig = request.headers.get("x-zoho-webhook-signature", "")
    ok = any(token and hmac.compare_digest(token.encode(), s.encode()) for s in secrets)
    if not ok and sig:
        ok = signature_ok(sig, signed, raw.decode("utf-8", errors="replace"), secrets)
    if not ok:
        raise HTTPException(status_code=401, detail="invalid webhook")
    module = str(params.get("module") or "").strip()
    if module not in SINGLE_KEY:
        raise HTTPException(status_code=422, detail=f"unknown module: {module[:40]}")
    # Small body {module, id, modified}, or Zoho's "Default Payload" (the whole record, e.g. {"bill": {...}}).
    id_field = SPECS[module].id_field
    nested = params.get(SINGLE_KEY[module]) if isinstance(params.get(SINGLE_KEY[module]), dict) else {}
    if (
        not nested
    ):  # the Default Payload's top-level key may differ: take the object that carries the id field
        nested = next((v for v in params.values() if isinstance(v, dict) and v.get(id_field)), {})
    zoho_id = str(params.get("id") or params.get(id_field) or nested.get(id_field) or "").strip()
    modified = str(
        params.get("modified") or params.get("last_modified_time") or nested.get("last_modified_time") or ""
    ).strip()[:40]
    if not ID.match(zoho_id):
        raise HTTPException(status_code=422, detail="id is missing or invalid")
    payload: dict[str, Any] = {"module": module, "id": zoho_id, "modified": modified}
    if full_record(module, zoho_id, nested):
        payload["record"] = scrub(nested)  # bank and card numbers masked before anything is stored
    new = enqueue(session, module, zoho_id, modified, payload)
    session.commit()
    return {"accepted": True, "duplicate": not new}
