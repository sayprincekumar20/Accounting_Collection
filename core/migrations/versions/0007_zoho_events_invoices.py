"""Zoho webhook events and the live invoice copy (wave 2).

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zoho_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("record_id", sa.String(60)),
        sa.Column("applied", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.String(200)),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_zoho_events_received_at", "zoho_events", ["received_at"])
    op.create_index("ix_zoho_events_record_id", "zoho_events", ["record_id"])
    op.create_table(
        "invoices",
        sa.Column("invoice_id", sa.String(40), primary_key=True),
        sa.Column("invoice_number", sa.String(60)),
        sa.Column("customer_id", sa.String(40)),
        sa.Column("customer_name", sa.String(300)),
        sa.Column("status", sa.String(30)),
        sa.Column("invoice_date", sa.String(10)),
        sa.Column("due_date", sa.String(10)),
        sa.Column("total", sa.Numeric(14, 2)),
        sa.Column("balance", sa.Numeric(14, 2)),
        sa.Column("currency_code", sa.String(8)),
        sa.Column("salesperson_name", sa.String(120)),
        sa.Column("last_modified", sa.String(40)),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("raw", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_invoices_invoice_number", "invoices", ["invoice_number"])
    op.create_index("ix_invoices_customer_id", "invoices", ["customer_id"])


def downgrade() -> None:
    op.drop_table("invoices")
    op.drop_table("zoho_events")
