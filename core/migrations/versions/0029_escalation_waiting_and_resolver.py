"""Escalations: a 'waiting for customer' status, who resolved it (apart from who it is assigned to), and the old n8n
"Not reached by phone" rows closed (a missed call is a call follow-up, not an escalation; Prince, 11 Dec 2026). Nothing is
deleted: those rows stay in history as resolved, with a note.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

NOTE = "Moved to call follow-ups: a missed call is not an escalation"


def upgrade() -> None:
    op.drop_constraint("ck_escalations_status", "escalations", type_="check")
    op.alter_column("escalations", "status", type_=sa.String(20))
    op.create_check_constraint(
        "ck_escalations_status",
        "escalations",
        "status in ('open','in_progress','waiting_customer','resolved')",
    )
    op.add_column("escalations", sa.Column("resolved_by", sa.String(120), nullable=False, server_default=""))
    op.execute(
        sa.text(
            "UPDATE escalations SET status = 'resolved', resolved_at = now(), resolved_by = 'system', "
            "ar_note = CASE WHEN ar_note = '' THEN :note ELSE ar_note || ' | ' || :note END "
            "WHERE status <> 'resolved' AND reason ILIKE 'not reached by phone%'"
        ).bindparams(note=NOTE)
    )


def downgrade() -> None:
    op.execute("UPDATE escalations SET status = 'in_progress' WHERE status = 'waiting_customer'")
    op.drop_column("escalations", "resolved_by")
    op.drop_constraint("ck_escalations_status", "escalations", type_="check")
    op.alter_column("escalations", "status", type_=sa.String(12))
    op.create_check_constraint(
        "ck_escalations_status", "escalations", "status in ('open','in_progress','resolved')"
    )
