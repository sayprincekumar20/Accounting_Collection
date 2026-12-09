"""Zoho CRM Accounts "Bill to parent" checkbox (read-only copy; null = not known).

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("crm_accounts", sa.Column("bill_to_parent", sa.Boolean, nullable=True))


def downgrade() -> None:
    op.drop_column("crm_accounts", "bill_to_parent")
