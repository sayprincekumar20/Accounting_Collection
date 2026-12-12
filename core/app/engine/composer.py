"""What a reminder says and which channel carries it. Everything comes from the frozen invoice_snapshot of the queue row.

Ported from the n8n nodes "Build client with queue item" (channel) and "Build Message Text" (texts) of workflow 01.
The statement is sent as a file, so no text here ever carries a link."""

import re
from datetime import datetime
from typing import Any

COMPANY = "Rare Global Food Trading Corp"
SMS_MAX = 155  # one SMS part
BAD_FILE_CHARS = re.compile(r'[/\\:*?"<>|]')


def choose_channel(mobile: str | None, email: str | None, *, overdue_total: float) -> str | None:
    """Email first (Prince, 12 Dec 2026): a client with a usable email gets the reminder by email (Grace still calls);
    if it fails or bounces, the fallback is Viber, SMS, then WhatsApp. Without an email, an 11+ digit mobile with
    something overdue goes by Viber, any other mobile by SMS. A bounced email is blanked before this is called."""
    if (email or "").strip():
        return "email"
    digits = re.sub(r"\D", "", mobile or "")
    if digits:
        return "viber" if len(digits) >= 11 and overdue_total > 0 else "sms"
    return None


def _money(n: float) -> str:
    return f"PHP {float(n or 0):,.2f}"


def _date(raw: Any) -> str:
    try:
        d = datetime.strptime(str(raw)[:10], "%Y-%m-%d")
    except ValueError:
        return str(raw) if raw else "N/A"
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def _branches(snap: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for i in snap.get("invoices", []):
        out.setdefault(str(i.get("customer_name") or snap.get("payer") or ""), []).append(i)
    return list(out.items())


def _long(snap: dict[str, Any], lines: str, pdf_note: bool) -> str:
    who = snap.get("person") or snap.get("payer") or ""
    msg = (
        f"Hi {who},\n\nThis is a friendly reminder that the following invoice(s) from {COMPANY}. "
        f"remain outstanding:\n\n{lines}\n\n\U0001f4b0 Total Outstanding : {_money(_total(snap))}\n\n"
    )
    if pdf_note:
        msg += "The full itemized statement is attached as a PDF.\n\n"
    return (
        msg + "Kindly arrange payment at your earliest convenience to avoid any service disruptions. "
        "If payment has already been processed, please disregard this message.\n\nThank you!\n"
        + COMPANY
        + "."
    )


def _total(snap: dict[str, Any]) -> float:
    return sum(float(i.get("balance") or 0) for i in snap.get("invoices", []))


def _sms(snap: dict[str, Any]) -> str:
    invoices = snap.get("invoices", [])
    overdue = sum(1 for i in invoices if i.get("overdue"))
    current = len(invoices) - overdue

    def count(n: int, kind: str) -> str:
        return f"{n} {kind} {'invoice' if n == 1 else 'invoices'}"

    parts = [count(n, k) for n, k in ((overdue, "overdue"), (current, "current")) if n]
    what = " and ".join(parts) or "an outstanding balance"
    first = str(snap.get("person") or "").strip().split(" ")[0]
    hi = f"Hi {first}" if first else "Hi"
    tail = " Please settle or reply with your payment date. Thank you!"
    short = " Please settle or reply with your payment date."

    def build(h: str, co: str, end: str) -> str:
        return f"{h}, you have {what} with {co} totaling {_money(_total(snap))}.{end}"

    options = [
        build(hi, COMPANY, tail),
        build(hi, "Rare Global Food", tail),
        build(hi, "Rare Global Food", short),
        build("Hi", "Rare Global Food", tail),
        build("Hi", "Rare Global Food", short),
    ]
    return next((o for o in options if len(o) <= SMS_MAX), options[-1])


def compose(channel: str, snap: dict[str, Any]) -> str:
    if channel == "sms":
        return _sms(snap)
    if channel == "email":
        blocks = []
        for name, invs in _branches(snap):
            lines = [f"Branch Name : {name}"]
            lines += [
                f"  \U0001f4c4 INV {i.get('number')} — {_money(i.get('balance'))} (Due: {_date(i.get('due_date'))})"
                for i in invs
            ]
            lines.append(f"Amount Due : {_money(sum(float(i.get('balance') or 0) for i in invs))}")
            blocks.append("\n".join(lines))
        return _long(snap, "\n\n".join(blocks), pdf_note=True)
    lines = "\n".join(
        f"Branch: {name} — {_money(sum(float(i.get('balance') or 0) for i in invs))}"
        for name, invs in _branches(snap)
    )
    return _long(snap, lines, pdf_note=True)  # viber, whatsapp


def statement_filename(payer: str, branches: list[str], day: str) -> str:
    """'(BRANCH) PARENT - Statement - YYYY-MM-DD'. One branch gets its brackets; several branches share the payer's name."""
    clean = lambda t: BAD_FILE_CHARS.sub("-", t).strip()  # noqa: E731
    names = {b.strip() for b in branches if b and b.strip()}
    one = next(iter(names)) if len(names) == 1 else ""
    head = f"({clean(one)}) {clean(payer)}" if one and one.lower() != payer.strip().lower() else clean(payer)
    return f"{head} - Statement - {day}"
