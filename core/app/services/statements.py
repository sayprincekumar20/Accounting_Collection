"""Statement preview and confirmation. Nothing here sends anything: it draws and stores PDFs."""

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.client_tables import ClientTables
from app.config import Settings
from app.domain.common import parse_json
from app.domain.cycle import manila_today
from app.domain.groups import company_key
from app.domain.statement import statement_data
from app.models import Statement
from app.senders import gdrive
from app.services.statement_pdf import render_statement, statement_filename
from app.storage import LocalStatementStore


class ClientNotFound(LookupError):
    pass


class StatementChanged(RuntimeError):
    """The invoices changed after the preview was made: it must be previewed again."""


def current_statement(
    n8n: ClientTables, client_id: str, excluded: list[str] | None, now: datetime | None = None
) -> dict[str, Any]:
    rows = n8n.get_rows("clients", "client_id", client_id)
    if not rows:
        raise ClientNotFound(client_id)
    return statement_data(rows[0], excluded, manila_today(now or datetime.now(UTC)))


def preview_pdf(data: dict[str, Any]) -> bytes:
    return render_statement(data, preview=True)


def confirm_statement(
    session: Session,
    store: LocalStatementStore,
    data: dict[str, Any],
    *,
    client_id: str,
    actor: str,
    expected_hash: str | None = None,
    now: datetime | None = None,
    source: str = "confirm",
) -> tuple[Statement, bool]:
    """Confirm exactly what was previewed. Returns (statement, created); the same content twice on one day is a no-op."""
    if expected_hash and expected_hash != data["content_hash"]:
        raise StatementChanged("The invoices changed after the preview was made: preview it again.")
    # A manual PDF (Clients -> Contact) is compared with manual ones only, and an approved one with approved ones, so
    # a manual PDF never stands in for, or replaces, the PDF Accounting approved for the automation (Prince, 15 Dec).
    same_kind = Statement.source == "manual" if source == "manual" else Statement.source != "manual"
    latest = session.scalars(
        select(Statement)
        .where(Statement.client_id == client_id, same_kind)
        .order_by(Statement.version.desc())
        .limit(1)
    ).first()
    last_version = (
        session.scalar(select(func.max(Statement.version)).where(Statement.client_id == client_id)) or 0
    )
    # Same invoices on the same day: nothing new. A later day makes a new version, so the PDF says "As of" the day
    # Accounting approved or confirmed it (Prince, 14 Dec).
    if latest is not None and latest.content_hash == data["content_hash"] and latest.as_of == data["as_of"]:
        return latest, False
    version = last_version + 1
    pdf = render_statement(data, preview=False)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", data["client_name"]).strip("-")[:60] or "client"
    key = f"{slug}/{slug}-v{version}-{hashlib.sha256(pdf).hexdigest()[:10]}.pdf"
    store.save(key, pdf)
    row = Statement(
        client_id=client_id, company_key=company_key(client_id), client_name=data["client_name"][:200], version=version,
        content_hash=data["content_hash"], file_key=key, size_bytes=len(pdf), invoice_numbers=[r["si"] for r in data["rows"]],
        overdue=data["overdue"], current=data["current"], total=data["total"], as_of=data["as_of"], confirmed_by=actor[:80],
        confirmed_at=now or datetime.now(UTC), source=source,
    )  # fmt: skip
    session.add(row)
    audit.record(
        session, actor=actor, action="statement.confirmed", subject_type="client", subject_id=client_id,
        detail={"version": version, "total": data["total"], "invoices": row.invoice_numbers, "content_hash": data["content_hash"][:12]},
    )  # fmt: skip
    session.commit()
    return row, True


def statements_for_approval(
    session: Session,
    store: LocalStatementStore,
    n8n: ClientTables,
    settings: Settings,
    rows: list[dict[str, Any]],
    *,
    actor: str,
    now: datetime | None = None,
    http: Any = None,
) -> dict[str, Any]:
    """Make the statement PDF of every client that was just approved, from its ticked invoices, store it and copy it to
    Google Drive. `rows` are the approval rows (approved ones only matter). Never raises: a client that cannot be done is
    listed in `warnings`, the approval itself stays saved. Sends nothing."""
    made, warnings = 0, []
    for row in rows:
        if not row.get("approved"):
            continue
        client_id = str(row["client_id"])
        plan = row.get("invoice_plan") or {}
        # Unticked at approval, and invoices Accounting took out of the PDF column, are not on the statement.
        left_out = [str(n) for n in parse_json(row.get("excluded_invoices"), [])]
        left_out += [str(n) for n, c in plan.items() if not c.get("pdf", True)]
        try:
            data = current_statement(n8n, client_id, left_out, now)
            statement, _ = confirm_statement(
                session, store, data, client_id=client_id, actor=actor, now=now, source="approval"
            )
            made += 1
            if gdrive.configured(settings) and not statement.drive_file_id:
                name = statement_filename(statement.client_name, statement.as_of)
                statement.drive_file_id = gdrive.upload(
                    settings, name, store.read(statement.file_key), http=http
                )
                session.commit()
        except ClientNotFound:
            warnings.append(f"{row.get('client_name') or client_id}: client not found, no statement made.")
        except ValueError:
            warnings.append(
                f"{row.get('client_name') or client_id}: no invoice is on the PDF, no statement made."
            )
        except Exception as exc:  # Drive or storage trouble: the statement itself is kept
            session.rollback()
            warnings.append(f"{row.get('client_name') or client_id}: {type(exc).__name__} {str(exc)[:120]}")
    return {"made": made, "warnings": warnings}
