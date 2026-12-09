"""CRM contacts, Inventory customers and the account fields the contact rule needs (wave 2).

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("crm_accounts", sa.Column("credit_terms", sa.String(120)))
    op.add_column("crm_accounts", sa.Column("credit_limit", sa.Numeric(14, 2)))
    op.add_column("crm_accounts", sa.Column("industry", sa.String(200)))
    op.add_column("crm_accounts", sa.Column("owner_name", sa.String(200)))
    op.create_table(
        "crm_contacts",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("account_id", sa.String(40)),
        sa.Column("full_name", sa.String(300)),
        sa.Column("mobile", sa.String(60)),
        sa.Column("phone", sa.String(60)),
        sa.Column("email", sa.String(300)),
        sa.Column("contact_of", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("modified_time", sa.String(40)),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_crm_contacts_account_id", "crm_contacts", ["account_id"])
    op.create_table(
        "inventory_customers",
        sa.Column("customer_id", sa.String(40), primary_key=True),
        sa.Column("contact_name", sa.String(300)),
        sa.Column("zcrm_contact_id", sa.String(40)),
        sa.Column("zcrm_account_id", sa.String(40)),
        sa.Column("payment_terms", sa.Integer()),
        sa.Column("payment_terms_label", sa.String(80)),
        sa.Column("email", sa.String(300)),
        sa.Column("phone", sa.String(60)),
        sa.Column("mobile", sa.String(60)),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("inventory_customers")
    op.drop_index("ix_crm_contacts_account_id", table_name="crm_contacts")
    op.drop_table("crm_contacts")
    for c in ("owner_name", "industry", "credit_limit", "credit_terms"):
        op.drop_column("crm_accounts", c)
