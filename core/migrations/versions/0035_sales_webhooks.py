"""Sales Platform by webhooks both ways (Prince, 15 and 21 Dec 2026): held orders arrive from the Sales Platform, the
AR team's decisions go back to it. Three tables: the orders as last described, the decisions, the deliveries seen.

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_orders",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("so_ref", sa.String(40), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False, server_default=""),
        sa.Column("customer_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("customer_name", sa.Text, nullable=False, server_default=""),
        sa.Column("total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("order", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_event", sa.String(40), nullable=False, server_default=""),
        sa.Column("last_event_at", sa.DateTime(timezone=True)),
        sa.Column("not_in_snapshot_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sales_orders_status", "sales_orders", ["status"])
    op.create_table(
        "sales_decisions",
        sa.Column("decision_id", sa.String(36), primary_key=True),
        sa.Column("order_id", sa.String(64), nullable=False),
        sa.Column("so_ref", sa.String(40), nullable=False, server_default=""),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("decided_by", sa.String(80), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(12), nullable=False, server_default="sending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_try_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text, nullable=False, server_default=""),
        sa.Column("result_message", sa.Text, nullable=False, server_default=""),
        sa.Column("applied_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_sales_decisions_order_id", "sales_decisions", ["order_id"])
    op.create_table(
        "sales_webhook_deliveries",
        sa.Column("delivery_id", sa.String(80), primary_key=True),
        sa.Column("event", sa.String(40), nullable=False, server_default=""),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("sales_webhook_deliveries")
    op.drop_index("ix_sales_decisions_order_id", "sales_decisions")
    op.drop_table("sales_decisions")
    op.drop_index("ix_sales_orders_status", "sales_orders")
    op.drop_table("sales_orders")
