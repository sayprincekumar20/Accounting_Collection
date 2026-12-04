"""Reads a file a client sent on WhatsApp (a deposit slip photo, a PDF). Read-only: it downloads the file with one GET and
turns it into text for the reply agent. It never uploads or sends anything. The text is marked unverified, because a
photo of a slip is the client's claim, not proof of payment."""

import base64
import io
from typing import Any
from urllib.parse import urlparse

import httpx

MAX_BYTES = 8_000_000
IMAGE_PROMPT = (
    "A client of a food supplier in the Philippines sent this image to the accounts receivable team. If it is a bank "
    "deposit slip, transfer screenshot, check, receipt or similar, list the amount, date, reference number, bank and "
    "payer name exactly as printed. Otherwise describe it in one sentence. Plain text, no guesses."
)


def media_url_ok(url: str) -> bool:
    """Only Twilio's own https media addresses are ever fetched (no other host, no redirects to elsewhere)."""
    p = urlparse(url)
    return (
        p.scheme == "https"
        and bool(p.hostname)
        and (p.hostname == "twilio.com" or p.hostname.endswith(".twilio.com"))
    )


def fetch(url: str, account_sid: str, auth_token: str, http: Any = None) -> tuple[bytes, str]:
    if not media_url_ok(url):
        raise ValueError("media address is not a Twilio address")
    client = http or httpx.Client(timeout=20, follow_redirects=False)
    r = client.get(url, auth=(account_sid, auth_token))
    if r.status_code in (301, 302, 303, 307, 308):  # Twilio serves the file from a signed storage address
        loc = r.headers.get("location", "")
        if urlparse(loc).scheme != "https":
            raise ValueError("bad redirect")
        r = client.get(loc)  # signed address: no credentials sent
    r.raise_for_status()
    data = r.content
    if len(data) > MAX_BYTES:
        raise ValueError("file too large")
    return data, r.headers.get("content-type", "").split(";")[0].strip().lower()


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return " ".join((p.extract_text() or "") for p in reader.pages[:5]).strip()


def describe_image(model: Any, data: bytes, mime: str) -> str:
    from langchain_core.messages import HumanMessage

    uri = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    msg = HumanMessage(
        content=[{"type": "text", "text": IMAGE_PROMPT}, {"type": "image_url", "image_url": {"url": uri}}]
    )
    return str(model.invoke([msg]).content).strip()


def read_attachment(url: str, *, account_sid: str, auth_token: str, model: Any, http: Any = None) -> str:
    """One line for the agent. Never raises: any failure becomes a note that the file could not be read."""
    try:
        data, mime = fetch(url, account_sid, auth_token, http)
        if mime.startswith("image/"):
            text = describe_image(model, data, mime)
        elif mime == "application/pdf":
            text = pdf_text(data)
        else:
            return f"[The client sent a file ({mime or 'unknown type'}) that could not be read. Ask the AR team to open it.]"
        if not text:
            return "[The client sent a file with no readable text. Ask the AR team to open it.]"
        return f"[Attachment from the client, read automatically and NOT verified as real payment proof: {text[:1500]}]"
    except Exception:
        return "[The client sent a file that could not be read. Ask the AR team to open it.]"
