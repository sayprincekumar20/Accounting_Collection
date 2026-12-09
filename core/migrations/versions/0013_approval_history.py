"""Approval history: every approval action, per company and weekly cycle, with the invoices at that moment.

The agents answer a client's own message from this when the current cycle has no approval. Filled from the existing
approval batches so past weeks are available from day one.

Revision ID: 0013
Revises: 0012
"""

import json
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

MANILA = timedelta(hours=8)


def _cycle_start(moment: datetime) -> datetime:
    manila = moment.astimezone(UTC) + MANILA
    back = ((manila.isoweekday() % 7) - 3 + 7) % 7
    midnight = datetime(manila.year, manila.month, manila.day, tzinfo=UTC) - timedelta(days=back)
    return midnight - MANILA


def upgrade() -> None:
    table = op.create_table(
        "approval_history",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("company_key", sa.String(200), nullable=False, index=True),
        sa.Column("client_id", sa.String(250), nullable=False),
        sa.Column("client_name", sa.String(200), nullable=False),
        sa.Column("cycle_start", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("approved_by", sa.String(80), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("excluded_invoices", postgresql.JSONB(), nullable=False),
        sa.Column("invoice_plan", postgresql.JSONB(), nullable=False),
        sa.Column("invoices", postgresql.JSONB(), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
    )
    conn = op.get_bind()
    rows = []
    for approved_at, approved_by, clients in conn.execute(
        sa.text("select approved_at, approved_by, clients from approval_batches order by approved_at")
    ):
        data = clients if isinstance(clients, list) else json.loads(clients or "[]")
        for c in data:
            invoices = [
                {
                    "invoice_number": str(i[0]),
                    "balance": i[1],
                    "status": "CURRENT" if i[2] == "C" else "OVERDUE",
                }
                for i in c.get("invoices", [])
                if isinstance(i, list) and len(i) >= 3
            ]
            rows.append(
                {
                    "company_key": str(c.get("client_id", "")).split("___")[0].strip().lower(),
                    "client_id": str(c.get("client_id", "")),
                    "client_name": str(c.get("client_name", ""))[:200],
                    "cycle_start": _cycle_start(approved_at),
                    "approved": True,
                    "approved_by": approved_by,
                    "approved_at": approved_at,
                    "excluded_invoices": [str(x) for x in c.get("excluded", [])],
                    "invoice_plan": {},
                    "invoices": invoices,
                    "note": "",
                    "source": "backfill",
                }
            )
    if rows:
        op.bulk_insert(table, rows)


def downgrade() -> None:
    op.drop_table("approval_history")
