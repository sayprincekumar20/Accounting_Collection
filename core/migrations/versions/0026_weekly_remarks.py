"""Weekly AR report remarks kept in the core (replaces n8n's weekly_remarks table).

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "weekly_remarks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False),
        sa.Column("invoice_number", sa.String(60), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("remarks", sa.String(500), nullable=False, server_default=""),
        sa.UniqueConstraint("client_id", "invoice_number", "week", name="uq_weekly_remarks"),
    )
    op.create_index("ix_weekly_remarks_client_id", "weekly_remarks", ["client_id"])
    op.create_index("ix_weekly_remarks_week", "weekly_remarks", ["week"])


def downgrade() -> None:
    op.drop_table("weekly_remarks")
