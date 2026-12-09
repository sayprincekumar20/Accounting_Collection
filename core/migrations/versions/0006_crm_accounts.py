"""CRM account fields for the dashboard filters (wave 2).

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_accounts",
        sa.Column("zoho_id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("name_key", sa.String(300), nullable=False),
        sa.Column("customer_status", sa.String(40)),
        sa.Column("channel", sa.String(120)),
        sa.Column("sub_channel", sa.String(200)),
        sa.Column("account_level", sa.String(40)),
        sa.Column("parent_account", sa.String(300)),
        sa.Column("collection_schedule", postgresql.JSONB(), nullable=False),
        sa.Column("modified_time", sa.String(40)),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_crm_accounts_name_key", "crm_accounts", ["name_key"])


def downgrade() -> None:
    op.drop_index("ix_crm_accounts_name_key", table_name="crm_accounts")
    op.drop_table("crm_accounts")
