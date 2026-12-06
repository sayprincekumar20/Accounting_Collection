"""Read-only Gmail intake: finds client replies in the collections mailbox and hands each to the reply agent.

It never changes the mailbox (no read marks, labels or sends). A message is answered once: its Gmail id is the
external id. Only mail from an address that belongs to a known client is used; everything else is skipped."""

import base64
import re
from datetime import UTC, datetime
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any

import httpx

from app.config import Settings

API = "https://gmail.googleapis.com/gmail/v1/users/me"
AUTOMATED = re.compile(r"(no-?reply|do-?not-?reply|mailer-daemon|postmaster|notification)", re.I)
QUOTE_START = re.compile(r"^(On .{5,200}wrote:|-{2,}\s*Original Message|From:\s.+|Sent from my )", re.I)


class GmailError(Exception):
    pass


class GmailClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.http = http or httpx.Client(timeout=30)
        self._token = ""

    def configured(self) -> bool:
        s = self.s
        return bool(s.gmail_client_id and s.gmail_client_secret and s.gmail_refresh_token)

    def _auth(self) -> dict[str, str]:
        if not self._token:
            r = self.http.post(
                "https://oauth2.googleapis.com/token",
                data={"grant_type": "refresh_token", "client_id": self.s.gmail_client_id,
                      "client_secret": self.s.gmail_client_secret, "refresh_token": self.s.gmail_refresh_token},
            )  # fmt: skip
            body = r.json() if r.content else {}
            if r.status_code != 200 or "access_token" not in body:
                raise GmailError(
                    f"Google refused the token request: {str(body.get('error', r.status_code))[:80]}"
                )
            self._token = body["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        r = self.http.get(f"{API}/{path}", params=params, headers=self._auth())
        if r.status_code != 200:
            raise GmailError(
                f"Gmail answered {r.status_code} for {path.split('/')[0]} (check the token's read scope)"
            )
        return r.json()

    def recent_ids(self, since_hours: int, limit: int) -> list[str]:
        days = max(1, -(-since_hours // 24))
        data = self._get("messages", {"q": f"in:inbox newer_than:{days}d", "maxResults": limit})
        return [m["id"] for m in data.get("messages", [])]

    def message(self, message_id: str) -> dict[str, Any]:
        return parse_message(self._get(f"messages/{message_id}", {"format": "full"}))


def _text_of(payload: dict[str, Any]) -> str:
    def decode(data: str) -> str:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")

    plain, html = [], []

    def walk(part: dict[str, Any]) -> None:
        mime, data = part.get("mimeType", ""), (part.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(decode(data))
        elif data and mime == "text/html":
            html.append(decode(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    if plain:
        return "\n".join(plain)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", "\n".join(html))).strip()


def strip_quote(text: str) -> str:
    """Only what the client newly wrote: cut at the first quoted-history line."""
    kept = []
    for line in text.replace("\r", "").split("\n"):
        if QUOTE_START.match(line.strip()) or line.lstrip().startswith(">"):
            break
        kept.append(line)
    return "\n".join(kept).strip()


def parse_message(raw: dict[str, Any]) -> dict[str, Any]:
    headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
    try:
        when = parsedate_to_datetime(headers["date"]).astimezone(UTC)
    except (KeyError, TypeError, ValueError):
        when = datetime.fromtimestamp(int(raw.get("internalDate", "0")) / 1000, UTC)
    return {
        "id": raw["id"], "thread_id": raw.get("threadId", ""), "from": parseaddr(headers.get("from", ""))[1].lower(),
        "subject": headers.get("subject", ""), "occurred_at": when, "message_id_header": headers.get("message-id", ""),
        "automated": bool(headers.get("auto-submitted", "no").lower() != "no" or headers.get("x-autoreply")
                          or headers.get("precedence", "").lower() in ("bulk", "auto_reply", "junk")),
        "text": strip_quote(_text_of(raw.get("payload", {}))),
    }  # fmt: skip


def client_by_email(clients: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Email address -> client (the address in the client id, and the contact email on the row)."""
    out: dict[str, dict[str, Any]] = {}
    for c in clients:
        addrs = {str(c["client_id"]).split("___")[-1].lower(), str(c.get("email") or "").lower()}
        for a in addrs:
            if "@" in a:
                out.setdefault(a, c)
    return out


def run_intake(
    gmail: Any, *, clients: list[dict[str, Any]], handle: Any, own_address: str, since_hours: int = 24, limit: int = 50,
    dry_run: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """handle(client, message_dict) -> (draft, duplicate). Returns counts and what was skipped, and why."""
    by_email = client_by_email(clients)
    out: dict[str, Any] = {"read": 0, "answered": 0, "duplicates": 0, "skipped": {}, "drafts": []}

    def skip(why: str) -> None:
        out["skipped"][why] = out["skipped"].get(why, 0) + 1

    for mid in gmail.recent_ids(since_hours, limit):
        out["read"] += 1
        msg = gmail.message(mid)
        sender = msg["from"]
        if sender == own_address.lower():
            skip("our own message")
        elif msg["automated"] or AUTOMATED.search(sender):
            skip("automatic mail")
        elif sender not in by_email:
            skip("not from a known client")
        elif not msg["text"].strip():
            skip("no new text")
        elif dry_run:
            out["answered"] += 1
        else:
            draft, dup = handle(by_email[sender], msg)
            out["duplicates" if dup else "answered"] += 1
            out["drafts"].append({"draft_id": draft.id, "client_id": draft.client_id, "status": draft.status})
    return out
