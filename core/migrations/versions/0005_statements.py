"""Confirmed statement PDFs (wave 2).

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "statements",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.String(250), nullable=False),
        sa.Column("company_key", sa.String(200), nullable=False),
        sa.Column("client_name", sa.String(200), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("file_key", sa.String(300), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("invoice_numbers", postgresql.JSONB(), nullable=False),
        sa.Column("overdue", sa.String(30), nullable=False),
        sa.Column("current", sa.String(30), nullable=False),
        sa.Column("total", sa.String(30), nullable=False),
        sa.Column("as_of", sa.String(10), nullable=False),
        sa.Column("confirmed_by", sa.String(80), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("client_id", "version", name="uq_statements_client_version"),
    )
    op.create_index("ix_statements_client_id", "statements", ["client_id"])


def downgrade() -> None:
    op.drop_index("ix_statements_client_id", table_name="statements")
    op.drop_table("statements")
