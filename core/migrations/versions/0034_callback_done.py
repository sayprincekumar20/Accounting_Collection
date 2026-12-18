"""Clients who call back Grace's AR number show in To do -> Calls until AR marks them done (Prince, 18 Dec 2026).
A new call from the same number opens the item again.

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("callback_log", sa.Column("done_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("callback_log", sa.Column("done_by", sa.String(80), nullable=True))
    # Rows recorded before this change were already shown to AR as alerts: start them closed.
    op.execute("update callback_log set done_at = now(), done_by = 'before To do' where done_at is null")


def downgrade() -> None:
    op.drop_column("callback_log", "done_by")
    op.drop_column("callback_log", "done_at")
