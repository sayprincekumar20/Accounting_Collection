"""Draft bills saved from the Finance Hub (Prince, 23 Dec 2026, step 1): one row per Save, and the write lock.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json = postgresql.JSONB(astext_type=sa.Text())
    now = sa.text("now()")
    op.create_table(
        "pur_bill_writes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("actor", sa.String(80), nullable=False),
        sa.Column("zoho_id", sa.String(40)),
        sa.Column("vendor_zoho_id", sa.String(40)),
        sa.Column("bill_number", sa.String(60)),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("body", json, server_default="{}", nullable=False),
        sa.Column("expected_modified", sa.String(40)),
        sa.Column("result", json, server_default="{}", nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.UniqueConstraint("request_id", name="uq_pur_bill_writes_request"),
    )
    op.create_index("ix_pur_bill_writes_state", "pur_bill_writes", ["state"])
    op.create_table(
        "pur_settings",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", json, server_default="{}", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_by", sa.String(80)),
    )


def downgrade() -> None:
    op.drop_table("pur_settings")
    op.drop_index("ix_pur_bill_writes_state", table_name="pur_bill_writes")
    op.drop_table("pur_bill_writes")
