"""The AR team's note on an escalation (worklist), stored with the escalation.

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("escalations", sa.Column("ar_note", sa.String(500), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("escalations", "ar_note")
