"""Members of the CRM 'Sales Team' group.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_team_members",
        sa.Column("name_key", sa.String(200), primary_key=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sales_team_members")
