"""Parent account id on CRM accounts (the parent's contacts are part of the contact rule); free-length contact fields.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TEXT_COLUMNS = {
    "crm_contacts": ("full_name", "mobile", "phone", "email"),
    "inventory_customers": ("contact_name", "email", "phone", "mobile", "payment_terms_label"),
}


def upgrade() -> None:
    op.add_column("crm_accounts", sa.Column("parent_account_id", sa.String(40)))
    for table, cols in TEXT_COLUMNS.items():
        for c in cols:
            op.alter_column(table, c, type_=sa.Text())


def downgrade() -> None:
    op.drop_column("crm_accounts", "parent_account_id")
