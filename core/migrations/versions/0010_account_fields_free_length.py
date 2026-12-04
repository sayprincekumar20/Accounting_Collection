"""Free-length / wider CRM account fields (credit terms, credit limit, industry, owner).

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for c in ("credit_terms", "industry", "owner_name"):
        op.alter_column("crm_accounts", c, type_=sa.Text())
    op.alter_column("crm_accounts", "credit_limit", type_=sa.Numeric(20, 2))


def downgrade() -> None:
    pass
