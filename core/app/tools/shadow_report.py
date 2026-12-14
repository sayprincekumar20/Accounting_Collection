"""What the backend worked out in shadow mode (dry runs), from the audit log.

    python -m app.tools.shadow_report --hours 24

In shadow mode n8n still does the work and the backend only records what it WOULD have done. This report shows how
many requests came in, who made them, and the latest ones, so you can see that the backend understood them.
(The audit-log lines of the assistant are dry-run only and store nothing, so they are not counted here.)
"""

import argparse
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import AuditLog

DRY_RUN_ACTIONS = ("approvals.dry_run", "escalation.status_dry_run", "issue.event_dry_run")
LABELS = {
    "approvals.dry_run": "approvals (Collection Approvals)",
    "escalation.status_dry_run": "escalation status changes",
    "issue.event_dry_run": "issue history lines",
}


def build_report(session: Session, since: datetime, *, latest: int = 10) -> dict[str, Any]:
    counts = dict(
        session.execute(
            select(AuditLog.action, func.count())
            .where(AuditLog.action.in_(DRY_RUN_ACTIONS), AuditLog.at >= since)
            .group_by(AuditLog.action)
        ).all()
    )
    rows = session.scalars(
        select(AuditLog)
        .where(AuditLog.action.in_(DRY_RUN_ACTIONS), AuditLog.at >= since)
        .order_by(AuditLog.id.desc())
        .limit(latest)
    ).all()
    return {
        "since": since.isoformat(),
        "counts": {a: int(counts.get(a, 0)) for a in DRY_RUN_ACTIONS},
        "latest": [
            {
                "at": r.at.isoformat(),
                "actor": r.actor,
                "action": r.action,
                "subject": r.subject_id,
                "detail": r.detail,
            }
            for r in rows
        ],
    }


def render(report: dict[str, Any]) -> str:
    lines = [f"Shadow runs since {report['since']}"]
    for action, n in report["counts"].items():
        lines.append(f"  {LABELS[action]:34s} {n}")
    lines.append("Latest:")
    if not report["latest"]:
        lines.append("  (none yet)")
    for item in report["latest"]:
        d = item["detail"]
        if item["action"] == "approvals.dry_run":
            what = f"approved {d.get('approved')}, removed {d.get('removed')}, invoices changed for {len(d.get('selection_updated', []))}, skipped {len(d.get('skipped', []))}"
        elif item["action"] == "escalation.status_dry_run":
            what = f"{d.get('from')} -> {d.get('to')} (rows found: {d.get('updated')})"
        else:
            what = f"{d.get('event')}"
        lines.append(f"  {item['at'][:19]}  {item['actor']:20s} {LABELS[item['action']]}: {what}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args(argv)
    since = datetime.now(UTC) - timedelta(hours=args.hours)
    with Session(get_engine()) as session:
        print(render(build_report(session, since)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
