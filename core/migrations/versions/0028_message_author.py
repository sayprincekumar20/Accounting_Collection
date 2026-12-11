"""Who wrote each stored message (client, reminder, ai, ar, grace, system) and, for AR replies, who sent it.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("client_messages", sa.Column("author", sa.String(12), nullable=True))
    op.add_column("client_messages", sa.Column("sent_by", sa.String(80), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("client_messages", "sent_by")
    op.drop_column("client_messages", "author")
