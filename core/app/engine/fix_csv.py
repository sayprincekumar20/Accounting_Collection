"""The Contacts-to-Fix list as a spreadsheet for AR, once a week (Tuesday, before the Wednesday approvals).
The dashboard alert is always raised; the email is held while outbound is locked. The alert carries counts only."""

import csv
import io
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.alerts import raise_alert
from app.outbound import OutboundDisabled

HEADER = ["Client", "Problem", "Accounts involved", "Invoices", "How to fix", "Code"]


def fix_csv(items: list[dict[str, Any]]) -> str:
    rows = sorted(
        (
            [
                str(f.get("payer_name", "")), str(f.get("label") or f.get("code", "")), str(f.get("chain") or ""),
                str(f.get("detail", "")), str(f.get("how_to_fix") or ""), str(f.get("code", "")),
            ]
            for f in items
        ),
        key=lambda r: (r[1], r[0]),
    )  # fmt: skip
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADER)
    writer.writerows(rows)
    return buf.getvalue()


def send_weekly_fix_csv(
    session: Session, settings: Settings, items: list[dict[str, Any]], now: datetime, *, send: Callable[..., dict[str, Any]]
) -> dict[str, Any]:  # fmt: skip
    day = now.astimezone(ZoneInfo("Asia/Manila")).date().isoformat()
    out: dict[str, Any] = {"items": len(items), "emailed": False}
    if not settings.ar_report_email:
        out["why"] = "AR_REPORT_EMAIL is not set"
    else:
        try:
            send(to=settings.ar_report_email, subject=f"Contacts to fix - {day}", reply=False,
                 text=f"{len(items)} contact problem(s) stop clients from being reminded. The spreadsheet is attached; "
                 "each row says what to change in Zoho.", attachment=(f"Contacts to fix - {day}.csv", fix_csv(items).encode()))  # fmt: skip
            out["emailed"] = True
        except OutboundDisabled:
            out["why"] = "outbound locked"
        except Exception as exc:  # the dashboard alert below still tells AR
            out["why"] = f"email failed: {type(exc).__name__}"
    raise_alert(
        session, key=f"fix_csv:{day}", severity="info", category="fix_csv",
        title=f"Contacts to fix: {len(items)} problem(s) this week",
        detail="Download the spreadsheet from the Engine page (Contacts to fix)."
        + (" It was emailed to AR." if out["emailed"] else f" Not emailed ({out.get('why')})."),
        reopen=False,
    )  # fmt: skip
    session.commit()
    return out
