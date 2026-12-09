"""Statement preview and confirmation. Nothing here sends anything: it draws and stores PDFs."""

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.domain.cycle import manila_today
from app.domain.groups import company_key
from app.domain.statement import statement_data
from app.models import Statement
from app.n8n_mirror import N8nTables
from app.services.statement_pdf import render_statement
from app.storage import LocalStatementStore


class ClientNotFound(LookupError):
    pass


class StatementChanged(RuntimeError):
    """The invoices changed after the preview was made: it must be previewed again."""


def current_statement(
    n8n: N8nTables, client_id: str, excluded: list[str] | None, now: datetime | None = None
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
) -> tuple[Statement, bool]:
    """Confirm exactly what was previewed. Returns (statement, created); confirming the same content twice is a no-op."""
    if expected_hash and expected_hash != data["content_hash"]:
        raise StatementChanged("The invoices changed after the preview was made: preview it again.")
    latest = session.scalars(
        select(Statement).where(Statement.client_id == client_id).order_by(Statement.version.desc()).limit(1)
    ).first()
    if latest is not None and latest.content_hash == data["content_hash"]:
        return latest, False
    version = (latest.version if latest else 0) + 1
    pdf = render_statement(data, preview=False)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", data["client_name"]).strip("-")[:60] or "client"
    key = f"{slug}/{slug}-v{version}-{hashlib.sha256(pdf).hexdigest()[:10]}.pdf"
    store.save(key, pdf)
    row = Statement(
        client_id=client_id, company_key=company_key(client_id), client_name=data["client_name"][:200], version=version,
        content_hash=data["content_hash"], file_key=key, size_bytes=len(pdf), invoice_numbers=[r["si"] for r in data["rows"]],
        overdue=data["overdue"], current=data["current"], total=data["total"], as_of=data["as_of"], confirmed_by=actor[:80],
        confirmed_at=now or datetime.now(UTC),
    )  # fmt: skip
    session.add(row)
    audit.record(
        session, actor=actor, action="statement.confirmed", subject_type="client", subject_id=client_id,
        detail={"version": version, "total": data["total"], "invoices": row.invoice_numbers, "content_hash": data["content_hash"][:12]},
    )  # fmt: skip
    session.commit()
    return row, True
