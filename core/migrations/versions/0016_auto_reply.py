"""Automatic replies: where a reply goes, how sending went, and the per channel mode (review or auto).

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reply_drafts", sa.Column("reply_to", postgresql.JSONB(), server_default="{}", nullable=False)
    )
    op.add_column("reply_drafts", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("reply_drafts", sa.Column("send_error", sa.String(300), server_default="", nullable=False))
    op.create_table(
        "channel_modes",
        sa.Column("channel", sa.String(30), primary_key=True),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("updated_by", sa.String(80), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("mode in ('review','auto')", name="ck_channel_modes_mode"),
    )


def downgrade() -> None:
    op.drop_table("channel_modes")
    op.drop_column("reply_drafts", "send_error")
    op.drop_column("reply_drafts", "sent_at")
    op.drop_column("reply_drafts", "reply_to")
