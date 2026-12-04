"""Reply agent: drafts it writes and the flags it leaves on a client.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "client_flags",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False, index=True),
        sa.Column("note", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "reply_drafts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False, index=True),
        sa.Column("company_key", sa.String(200), nullable=False, index=True),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("inbound_message_id", sa.BigInteger(), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("notified_ar", sa.Boolean(), nullable=False),
        sa.Column("promise_recorded", sa.Boolean(), nullable=False),
        sa.Column("guard_notes", postgresql.JSONB(), nullable=False),
        sa.Column("tool_log", postgresql.JSONB(), nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_by", sa.String(80), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('draft','approved','rejected','sent','suppressed')", name="ck_reply_drafts_status"
        ),
    )


def downgrade() -> None:
    op.drop_table("reply_drafts")
    op.drop_table("client_flags")
