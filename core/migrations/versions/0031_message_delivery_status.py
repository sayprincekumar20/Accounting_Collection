"""Messages the AR team sends from the dashboard keep what the provider reported: delivered, or failed with its code
(Prince, 14 Dec 2026: WhatsApp templates showed 'Sent' while Twilio said undelivered 63012). Nothing existing changes.

Revision ID: 0031
Revises: 0030
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "client_messages", sa.Column("delivery_status", sa.String(20), nullable=False, server_default="")
    )
    op.add_column(
        "client_messages", sa.Column("delivery_error", sa.String(200), nullable=False, server_default="")
    )
    op.create_index("ix_client_messages_external_id", "client_messages", ["external_id"])


def downgrade() -> None:
    op.drop_index("ix_client_messages_external_id", table_name="client_messages")
    op.drop_column("client_messages", "delivery_error")
    op.drop_column("client_messages", "delivery_status")
