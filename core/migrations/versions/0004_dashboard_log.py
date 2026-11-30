"""Assistant audit log and browser error reports (wave 1): table and switch.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timestamp_text", sa.String(40), nullable=False),
        sa.Column("user_name", sa.String(80), nullable=False),
        sa.Column("session_id", sa.String(80), nullable=False),
        sa.Column("page", sa.String(200), nullable=False),
        sa.Column("action_id", sa.String(60), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("args", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("result_summary", sa.String(500), nullable=False),
    )
    op.create_index("ix_dashboard_log_at", "dashboard_log", ["at"])
    op.create_index("ix_dashboard_log_action_id", "dashboard_log", ["action_id"])
    switches = sa.table(
        "feature_switches",
        sa.column("key", sa.String),
        sa.column("mode", sa.String),
        sa.column("note", sa.Text),
        sa.column("updated_by", sa.String),
    )
    op.bulk_insert(
        switches,
        [
            {
                "key": "wave1.logs",
                "mode": "n8n",
                "note": "Assistant audit log and browser error reports (data only, nothing is sent)",
                "updated_by": "migration",
            }
        ],
    )


def downgrade() -> None:
    op.execute("delete from feature_switches where key = 'wave1.logs'")
    op.drop_index("ix_dashboard_log_action_id", table_name="dashboard_log")
    op.drop_index("ix_dashboard_log_at", table_name="dashboard_log")
    op.drop_table("dashboard_log")
