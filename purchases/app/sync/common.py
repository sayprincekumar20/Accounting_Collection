"""Shared sync rules: parse Zoho values, remove secrets, and save one record so an older copy never overwrites a newer
one (row lock + Zoho's last_modified_time)."""

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

SECRET_KEY = re.compile(r"(account_number|account_no|acct_no|iban|swift|routing|ifsc|card_number)", re.I)


def ts(value: Any) -> dt.datetime | None:
    """Zoho times look like 2026-12-21T10:00:00+0800."""
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value))
    except ValueError:
        try:
            return dt.datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return None


def day(value: Any) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def num(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def integer(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def text(value: Any, limit: int | None = None) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    return s[:limit] if limit else s


def last4(value: Any) -> str | None:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-4:] if digits else None


def scrub(obj: Any) -> Any:
    """A copy of a Zoho record with bank and card numbers reduced to their last 4 digits, at any depth. Used on every
    `raw` that is saved, so full numbers never reach the database, the API, exports or logs."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if SECRET_KEY.search(str(k)) and not isinstance(v, dict | list):
                out[k] = f"****{last4(v)}" if last4(v) else None
            else:
                out[k] = scrub(v)
        return out
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def upsert(
    session: Session,
    model: Any,
    org: str,
    zoho_id: str,
    modified: dt.datetime | None,
    fields: dict[str, Any],
    raw: dict[str, Any],
    now: dt.datetime,
) -> tuple[str, Any]:
    """Save one Zoho record. Returns ('created' | 'updated' | 'unchanged', row).

    The row is locked first (SELECT ... FOR UPDATE), and the save is skipped when the stored copy has the same or a
    newer Zoho modified time, so a late or repeated event can never overwrite newer data."""
    row = session.scalar(
        select(model).where(model.zoho_org_id == org, model.zoho_id == zoho_id).with_for_update()
    )
    if row is not None and row.zoho_last_modified and modified and row.zoho_last_modified >= modified:
        if row.deleted_in_zoho:
            row.deleted_in_zoho = False
        return "unchanged", row
    state = "updated" if row is not None else "created"
    if row is None:
        row = model(zoho_org_id=org, zoho_id=zoho_id, source="zoho")
        session.add(row)
    for k, v in fields.items():
        setattr(row, k, v)
    row.zoho_last_modified = modified
    row.synced_at = now
    row.deleted_in_zoho = False
    row.raw = scrub(raw)
    row.updated_by = "zoho-sync"
    session.flush()
    return state, row


def id_map(session: Session, model: Any, org: str) -> dict[str, int]:
    """Zoho id -> our id, for linking (items -> accounts, documents -> vendors)."""
    return {
        z: i
        for z, i in session.execute(select(model.zoho_id, model.id).where(model.zoho_org_id == org)).all()
        if z
    }
