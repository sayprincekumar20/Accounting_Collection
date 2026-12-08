"""Callbacks to the outbound-only number (who, how often, last thank-you SMS).

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "callback_log",
        sa.Column("phone", sa.String(20), primary_key=True),
        sa.Column("client_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("client_name", sa.Text, nullable=False, server_default=""),
        sa.Column("call_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sms_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_call_at", sa.DateTime(timezone=True)),
        sa.Column("last_sms_at", sa.DateTime(timezone=True)),
        sa.Column("last_call_id", sa.String(80), nullable=False, server_default=""),
        sa.Column("last_status", sa.String(30), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("callback_log")
