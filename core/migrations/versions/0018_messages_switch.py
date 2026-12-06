"""Switch for the Messages page reading the backend instead of n8n (conversations, escalations, promises).

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "insert into feature_switches (key, mode, note, updated_by) values "
            "('wave3.messages', 'n8n', 'Messages page and escalation/promise badges read the backend', 'migration') "
            "on conflict (key) do nothing"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("delete from feature_switches where key = 'wave3.messages'"))
