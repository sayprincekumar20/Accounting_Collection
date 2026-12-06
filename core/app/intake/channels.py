"""Inbound text channels (SMS, Viber, WhatsApp): who wrote, which client is that, and how to read the provider's request.

Receiving only: nothing here sends. Pure functions (no database, no network) so they are fully unit-tested."""

import base64
import hashlib
import hmac
import re
from typing import Any

from app.domain.clients_build import normalize_phone


def phone_key(raw: Any) -> str:
    """63xxxxxxxxxx for any way a Philippine number is written, '' when it is not a usable number."""
    cleaned = str(raw or "").replace("whatsapp:", "")
    return normalize_phone(cleaned) or ""


def client_by_phone(clients: list[dict[str, Any]], raw_phone: Any) -> dict[str, Any] | None:
    key = phone_key(raw_phone)
    if not key:
        return None
    for c in clients:
        if phone_key(c.get("phone")) == key:
            return c
    return None


def secret_ok(given: Any, allowed_csv: str) -> bool:
    allowed = [a.strip() for a in allowed_csv.split(",") if a.strip()]
    g = str(given or "").encode()
    return bool(g) and any(hmac.compare_digest(g, a.encode()) for a in allowed)


def parse_sms_event(body: dict[str, Any], *, viber_route_id: str, own_number: str) -> dict[str, Any] | None:
    """The SMS gateway's 'incoming_message' event -> {channel, phone, text, message_id}; None when it is to be ignored."""
    if body.get("event") != "incoming_message":
        return None
    phone = phone_key(body.get("from_number"))
    if not phone or (own_number and phone == phone_key(own_number)):
        return None
    text = str(body.get("content") or "").strip()
    if not text or not body.get("id"):
        return None
    is_viber = bool(viber_route_id) and str(body.get("phone_id") or "") == viber_route_id
    return {
        "channel": "viber" if is_viber else "sms",
        "phone": phone,
        "text": text,
        "message_id": str(body["id"]),
        "contact_id": str(body.get("contact_id") or ""),
    }


def parse_whatsapp_form(form: dict[str, str]) -> dict[str, Any] | None:
    text = str(form.get("Body") or "").strip()
    phone = phone_key(form.get("From"))
    sid = str(form.get("MessageSid") or "")
    media = int(form.get("NumMedia") or 0) if str(form.get("NumMedia") or "0").isdigit() else 0
    if not phone or not sid or (not text and not media):
        return None
    if media and not text:
        text = "[The client sent an attachment]"
    return {"channel": "whatsapp", "phone": phone, "text": text, "message_id": sid, "has_attachment": media > 0,
            "attachment_url": str(form.get("MediaUrl0") or "")}  # fmt: skip


def whatsapp_signature_ok(auth_token: str, url: str, form: dict[str, str], signature: str) -> bool:
    """The provider signs: HMAC-SHA1 over the full URL followed by each form field name and value, sorted by name."""
    if not auth_token or not signature:
        return False
    data = url + "".join(f"{k}{form[k]}" for k in sorted(form))
    expected = base64.b64encode(hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected, signature)


_WORDS = re.compile(r"\s+")


def one_line(text: str, limit: int = 300) -> str:
    return _WORDS.sub(" ", text or "").strip()[:limit]
