"""Shadow comparison: who would the engine contact this cycle, compared with who n8n queued. Read-only.

n8n's side is the landed copy of its reminder_queue table (n8n_rows, refreshed by the import tool); the engine's side is
this cycle's TEXT rows. Clients are matched by name, case and spacing ignored. Every difference carries the engine's own
reason so a person can judge whether it is an intended change (e.g. the new Bill-to-parent grouping) or a bug."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import EngineCycle, N8nRow, ReminderQueue

N8N_NOT_CONTACTED = {
    "SKIPPED_MULTIBRANCH", "SKIPPED_SALESPERSON", "SKIPPED_NOT_SALES_TEAM", "STALE", "PAID", "SUPPRESSED", "HELD",
}  # fmt: skip
CORE_NOT_CONTACTED = {"SKIPPED", "SUPPRESSED", "STALE", "WAITING_APPROVAL"}
AMOUNT_TOLERANCE = 0.5


def _key(name: Any) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def compare_queues(n8n: list[dict[str, Any]], core: list[dict[str, Any]]) -> dict[str, Any]:
    a = {
        _key(r["client_name"]): r
        for r in n8n
        if str(r.get("queue_status", "")).upper() not in N8N_NOT_CONTACTED
    }
    b = {_key(r["payer"]): r for r in core if r.get("status") not in CORE_NOT_CONTACTED}
    n8n_all = {_key(r["client_name"]): r for r in n8n}
    core_all = {_key(r["payer"]): r for r in core}
    diffs: list[dict[str, Any]] = []

    def add(key: str, kind: str, **extra: Any) -> None:
        name = b.get(key) or core_all.get(key) or a.get(key) or n8n_all.get(key) or {}
        client = name.get("payer") or name.get("client_name") or key
        diffs.append({"client": client, "kind": kind, **extra})

    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key), b.get(key)
        if x and not y:
            why = core_all.get(key, {})
            add(
                key,
                "only_in_n8n",
                n8n_status=x.get("queue_status"),
                core_status=why.get("status"),
                core_reason=why.get("reason"),
            )
        elif y and not x:
            add(
                key,
                "only_in_core",
                n8n_status=n8n_all.get(key, {}).get("queue_status"),
                core_status=y.get("status"),
                core_reason=y.get("reason"),
            )
        elif x and y:
            xc, yc = str(x.get("preferred_channel") or "").lower(), str(y.get("channel") or "").lower()
            if xc != yc:
                add(key, "channel_differs", n8n_channel=xc, core_channel=yc)
            elif (
                abs(float(x.get("collection_amount") or 0) - float(y.get("overdue_total") or 0))
                > AMOUNT_TOLERANCE
            ):
                add(
                    key,
                    "amount_differs",
                    n8n_amount=float(x.get("collection_amount") or 0),
                    core_amount=float(y.get("overdue_total") or 0),
                )
    kinds = ("only_in_n8n", "only_in_core", "channel_differs", "amount_differs")
    union = len(a.keys() | b.keys())
    agree = union - len(diffs)
    return {
        "agree": agree,
        "agreement_pct": round(100 * agree / union, 1) if union else 100.0,
        "counts": {k: sum(1 for d in diffs if d["kind"] == k) for k in kinds},
        "differences": diffs,
    }  # fmt: skip


def shadow_compare(session: Session) -> dict[str, Any]:
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle is None:
        return {"error": "no cycle built yet"}
    since = (cycle.start_at - timedelta(days=1)).date().isoformat()
    latest: dict[str, dict[str, Any]] = {}
    for row in session.scalars(select(N8nRow).where(N8nRow.table_name == "reminder_queue")):
        d = row.data
        created = str(d.get("created_date") or "")[:10]
        if created < since:
            continue
        k = _key(d.get("client_name"))
        if k not in latest or created >= str(latest[k].get("created_date") or "")[:10]:
            latest[k] = d
    core = [
        {
            "payer": (r.invoice_snapshot or {}).get("payer") or r.parent_key or r.group_key,
            "channel": r.channel, "status": r.status, "overdue_total": r.overdue_total, "reason": r.reason,
        }
        for r in session.scalars(select(ReminderQueue).where(ReminderQueue.cycle_id == cycle.id, ReminderQueue.kind == "TEXT"))
    ]  # fmt: skip
    imported = session.scalar(
        select(func.max(N8nRow.imported_at)).where(N8nRow.table_name == "reminder_queue")
    )
    out = compare_queues(list(latest.values()), core)
    out.update(
        cycle_id=cycle.id,
        n8n_rows=len(latest),
        core_rows=len(core),
        n8n_imported_at=imported.isoformat() if imported else None,
    )
    if imported is None or datetime.now(UTC) - imported > timedelta(hours=24):
        out["warning"] = (
            "the n8n copy is older than 24 hours or missing: run the import again before trusting this"
        )
    return out
