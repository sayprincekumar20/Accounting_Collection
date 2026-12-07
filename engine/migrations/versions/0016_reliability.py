"""Reliability: job heartbeat + recovery count, execution logs

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("verification_jobs",
                  sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("verification_jobs",
                  sa.Column("recoveries", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "execution_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("component", sa.String(20), nullable=False),
        sa.Column("logger", sa.String(120), nullable=False),
        sa.Column("event", sa.String(60), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=True),
        sa.Column("account_id", sa.String(32), nullable=True),
        sa.Column("batch_id", sa.String(36), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
    )
    op.create_index("ix_execution_logs_created", "execution_logs", ["created_at"])
    for col in ("level", "component", "event", "job_id", "account_id", "batch_id"):
        op.create_index(f"ix_execution_logs_{col}", "execution_logs", [col])


def downgrade() -> None:
    op.drop_table("execution_logs")
    op.drop_column("verification_jobs", "recoveries")
    op.drop_column("verification_jobs", "heartbeat_at")
