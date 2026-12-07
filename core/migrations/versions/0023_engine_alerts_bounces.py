"""Dashboard alerts of the reminder engine and the email bounces read from the mailbox.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "engine_alerts",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(200), nullable=False, unique=True),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("detail", sa.Text, nullable=False, server_default=""),
        sa.Column("affected", sa.String(300), nullable=False, server_default=""),
        sa.Column("suggested_fix", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.String(80)),
        sa.Column("occurrences", sa.Integer, nullable=False, server_default="1"),
        sa.CheckConstraint("severity in ('info','warning','urgent')", name="ck_engine_alerts_severity"),
        sa.CheckConstraint("status in ('open','resolved')", name="ck_engine_alerts_status"),
    )
    op.create_index("ix_engine_alerts_category", "engine_alerts", ["category"])
    op.create_index("ix_engine_alerts_status", "engine_alerts", ["status"])
    op.create_table(
        "email_bounces",
        sa.Column("message_id", sa.String(80), primary_key=True),
        sa.Column("address", sa.String(200), nullable=False),
        sa.Column("reason_code", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("subject", sa.String(200), nullable=False, server_default=""),
        sa.Column("detail", sa.String(400), nullable=False, server_default=""),
        sa.Column("contact_id", sa.String(40)),
        sa.Column("account_id", sa.String(40)),
        sa.Column("bounced_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_bounces_address", "email_bounces", ["address"])


def downgrade() -> None:
    op.drop_table("email_bounces")
    op.drop_table("engine_alerts")
