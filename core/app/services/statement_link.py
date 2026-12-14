"""Short-lived signed address for one statement PDF. WhatsApp's provider fetches the file from it to attach it to the
message (the client receives a document, not a link). The address works for one statement only and expires."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta


def _mac(secret: str, statement_id: int, exp: int) -> str:
    return hmac.new(secret.encode(), f"{statement_id}.{exp}".encode(), hashlib.sha256).hexdigest()


def sign(secret: str, statement_id: int, now: datetime, minutes: int = 30) -> tuple[int, str]:
    exp = int((now + timedelta(minutes=minutes)).timestamp())
    return exp, _mac(secret, statement_id, exp)


def verify(secret: str, statement_id: int, exp: int, sig: str, now: datetime) -> bool:
    if not secret or exp < int(now.astimezone(UTC).timestamp()):
        return False
    return hmac.compare_digest(sig, _mac(secret, statement_id, exp))


def media_token(secret: str, statement_id: int, now: datetime, minutes: int = 30) -> str:
    """The same signed address as one path segment, for a WhatsApp template whose media URL ends with a variable."""
    exp, sig = sign(secret, statement_id, now, minutes)
    return f"{statement_id}-{exp}-{sig}.pdf"


def read_media_token(secret: str, token: str, now: datetime) -> int | None:
    """The statement id of a valid, unexpired token; None otherwise."""
    parts = token.removesuffix(".pdf").split("-")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    statement_id, exp = int(parts[0]), int(parts[1])
    return statement_id if verify(secret, statement_id, exp, parts[2], now) else None
