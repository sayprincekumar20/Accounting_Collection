"""Checkpoint for the nightly / weekly runs, apart from the import's (Prince, 22 Dec 2026: a run stopped by the daily
Zoho budget continues where it stopped).

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pur_sync_state",
        sa.Column(
            "sweep_cursor", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("pur_sync_state", "sweep_cursor")
