"""Manual contacts: AR texts or calls a client from Clients -> Contact (Prince, 15 Dec 2026). They are reminder rows
marked manual, so delivery status, Grace's call results and the timeline work as for the automation, but the automation
never counts, retries or rebuilds them. A client can get several manual contacts in a week: the one-per-week rule only
holds for the automation's rows.

Revision ID: 0033
Revises: 0032
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reminder_queue", sa.Column("manual", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column("reminder_queue", sa.Column("requested_by", sa.String(80), nullable=True))
    op.drop_constraint("uq_reminder_cycle_group_kind", "reminder_queue", type_="unique")
    op.create_index(
        "uq_reminder_cycle_group_kind",
        "reminder_queue",
        ["cycle_id", "group_key", "kind"],
        unique=True,
        postgresql_where=sa.text("manual = false"),
    )


def downgrade() -> None:
    op.execute("delete from reminder_events where queue_id in (select id from reminder_queue where manual)")
    op.execute("delete from reminder_attempts where queue_id in (select id from reminder_queue where manual)")
    op.execute("delete from reminder_queue where manual")
    op.drop_index("uq_reminder_cycle_group_kind", table_name="reminder_queue")
    op.create_unique_constraint(
        "uq_reminder_cycle_group_kind", "reminder_queue", ["cycle_id", "group_key", "kind"]
    )
    op.drop_column("reminder_queue", "requested_by")
    op.drop_column("reminder_queue", "manual")
