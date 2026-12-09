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
