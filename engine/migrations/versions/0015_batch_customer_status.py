"""Batch check: Customer Status of the accounts in a batch (Active | Inactive)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("batch_runs", sa.Column("customer_status", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("batch_runs", "customer_status")
