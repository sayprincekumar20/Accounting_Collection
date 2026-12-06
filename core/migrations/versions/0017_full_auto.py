"""Full automation: the email thread of each message (reminder threads decide who answers) and no more review modes.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "client_messages", sa.Column("thread_id", sa.String(200), server_default="", nullable=False)
    )
    op.create_index("ix_client_messages_thread_id", "client_messages", ["thread_id"])
    op.drop_table("channel_modes")


def downgrade() -> None:
    op.create_table(
        "channel_modes",
        sa.Column("channel", sa.String(30), primary_key=True),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("updated_by", sa.String(80), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("mode in ('review','auto')", name="ck_channel_modes_mode"),
    )
    op.drop_index("ix_client_messages_thread_id", table_name="client_messages")
    op.drop_column("client_messages", "thread_id")
