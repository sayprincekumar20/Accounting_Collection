"""Client context: messages, promises, escalations and a rolling note per client.

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "client_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False, index=True),
        sa.Column("company_key", sa.String(200), nullable=False, index=True),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("cycle_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invoice_numbers", postgresql.JSONB(), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.UniqueConstraint("channel", "external_id", name="uq_client_messages_channel_external"),
        sa.CheckConstraint("direction in ('in','out')", name="ck_client_messages_direction"),
    )
    op.create_table(
        "promises",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False, index=True),
        sa.Column("company_key", sa.String(200), nullable=False, index=True),
        sa.Column("promise_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(60), nullable=False),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status in ('open','kept','broken','cancelled')", name="ck_promises_status"),
    )
    op.create_table(
        "escalations",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("ref", sa.String(120), nullable=False, unique=True),
        sa.Column("client_id", sa.String(250), nullable=False, index=True),
        sa.Column("company_key", sa.String(200), nullable=False, index=True),
        sa.Column("client_name", sa.String(200), nullable=False),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("assigned_to", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status in ('open','in_progress','resolved')", name="ck_escalations_status"),
    )
    op.create_table(
        "client_notes",
        sa.Column("client_id", sa.String(250), primary_key=True),
        sa.Column("note", sa.String(1200), nullable=False),
        sa.Column("generated_from_message_id", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    for table in ("client_notes", "escalations", "promises", "client_messages"):
        op.drop_table(table)
