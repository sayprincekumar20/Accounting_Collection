"""Rules the reply agent cannot talk its way around. Pure functions: no model, no database."""

import re
from datetime import datetime
from typing import Any

from app.domain.cycle import cycle_start

HOLDING = "Thank you for your message. Our Accounts Receivable team will follow up shortly."
_MISSING = re.compile(
    r"\b(not\s+(on\s+file|listed|available|recorded|found|indicated|provided|in\s+our\s+records)|n/a|none\s+(on\s+file|recorded))\b",
    re.I,
)
_ABOUT = re.compile(r"\b(po|p\.o\.|purchase order|dr|delivery receipt|invoice)\b", re.I)
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_INTERNAL = re.compile(
    r"approved for collections|approved invoices?|this (collection )?cycle|\bscope\b|not approved", re.I
)
_FAILURE = re.compile(
    r"\b(look\s?up|system|tool|database|connection|server)\b[^.!?]*\b(fail(ed|ing|ure)?|error|down|not working)\b"
    r"|\b(fail(ed|ing|ure)?|error)\b[^.!?]*\b(look\s?up|system|tool|database|connection|server)\b"
    r"|\btrouble (pulling|accessing|loading|getting)\b",
    re.I,
)
CHANNEL_LIMITS = {"sms": 150, "viber": 300, "whatsapp": 600}


def sanitize_reply(text: str, channel: str) -> str:
    """Same clean-up the n8n flow did: no dashes as punctuation, no links, never say something is 'not on file'."""
    text = re.sub(r"\s*[—–]\s*", ", ", text or "")
    text = re.sub(r",\s*,", ",", text).strip()
    text = _URL.sub("", text).strip()
    # Only the sentence that says a PO / DR / invoice is "not on file" is removed, never the rest of the reply.
    removed = False
    lines = []
    for line in text.split("\n"):
        kept = []
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if _MISSING.search(sentence) and _ABOUT.search(sentence):
                removed = True
            else:
                kept.append(sentence)
        lines.append(" ".join(kept).strip())
    if removed:
        text = "\n".join(ln for ln in lines if ln).strip()
        if text and not re.match(r"^(hi|hello|thanks|thank you|good)", text, re.I):
            text = "Thanks for your message.\n\n" + text
    limit = CHANNEL_LIMITS.get(channel.lower())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def out_of_scope_invoices(reply: str, scope: dict[str, Any], all_invoice_numbers: list[str]) -> list[str]:
    """Invoice numbers of this client named in the reply although Accounting did not approve them this cycle."""
    allowed = {str(i["invoice_number"]).lower() for i in scope.get("invoices", [])}
    text = reply.lower()
    hits = []
    for number in all_invoice_numbers:
        n = str(number).strip().lower()
        if len(n) >= 3 and n not in allowed and re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text):
            hits.append(str(number))
    return hits


def handoff_active(escalations: list[dict[str, Any]], now: datetime | None = None) -> bool:
    """While an escalation raised this cycle is unresolved (open, in progress, waiting for the customer), AR has the client:
    the AI Reply Agent only reads. Once AR resolves it, the agent answers again (Prince, 16 Dec 2026; before, it stayed
    silent for the rest of the cycle as n8n's ar_handoff_until did)."""
    start = cycle_start(now)
    return any(e["created_at"] >= start and e.get("status") != "resolved" for e in escalations)


def finalize(
    *, reply: str, channel: str, tool_calls: list[dict[str, Any]], scope: dict[str, Any],
    all_invoice_numbers: list[str], handoff: bool,
) -> dict[str, Any]:  # fmt: skip
    """The result the system trusts: flags come from tools that really succeeded, never from the model's claim."""
    notes: list[str] = []
    ok = [c["name"] for c in tool_calls if c.get("ok")]
    sentences = re.split(r"(?<=[.!?])\s+", (reply or "").strip())
    kept = [x for x in sentences if not _FAILURE.search(x)]
    if len(kept) != len(sentences):
        notes.append("reply mentioned an internal failure to the client; that sentence was removed")
        reply = " ".join(kept)
    text = sanitize_reply(reply, channel)
    if (reply or "").strip() and not text.strip():
        notes.append("nothing was left of the reply after clean-up; holding reply used")
        text = HOLDING
    bad = out_of_scope_invoices(text, scope, all_invoice_numbers)
    if bad:
        notes.append(
            f"reply named invoices outside this cycle's approval: {', '.join(bad)}; replaced with a holding reply"
        )
        text = HOLDING
    if _INTERNAL.search(text):
        notes.append("reply mentioned internal approval wording; replaced with a holding reply")
        text = HOLDING
    if not text.strip():
        notes.append("empty reply")
    suppressed = handoff or not text.strip()
    if handoff:
        notes.append("AR handoff active: reply not to be sent")
    return {
        "reply_text": text,
        "suppressed": suppressed,
        "notified_ar": "notify_ar_team" in ok,
        "promise_recorded": "record_payment_promise" in ok,
        "guard_notes": notes,
    }
