"""Reminder engine foundations: controls, schedule, runs, cycles, queue, attempts, events and the wave4 switch.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

CHANNELS = ("sms", "viber", "whatsapp", "email", "voice")
NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "engine_controls",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("updated_by", sa.String(80), nullable=False, server_default="system"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW),
    )
    op.create_table(
        "engine_schedule",
        sa.Column("job", sa.String(60), primary_key=True),
        sa.Column("days", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("start_time", sa.String(5), nullable=False, server_default="00:00"),
        sa.Column("end_time", sa.String(5), nullable=False, server_default="23:59"),
        sa.Column("every_minutes", sa.Integer, nullable=False, server_default="60"),
        sa.Column("tz", sa.String(40), nullable=False, server_default="Asia/Manila"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "engine_runs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("job", sa.String(60), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=NOW),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("ok", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("counters", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("error", sa.String(500)),
    )
    op.create_index("ix_engine_runs_job", "engine_runs", ["job"])
    op.create_index("ix_engine_runs_started_at", "engine_runs", ["started_at"])
    op.create_table(
        "engine_cycles",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("built_at", sa.DateTime(timezone=True)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "reminder_queue",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("cycle_id", sa.BigInteger, sa.ForeignKey("engine_cycles.id"), nullable=False),
        sa.Column("group_key", sa.String(300), nullable=False),
        sa.Column("old_client_id", sa.String(300)),
        sa.Column("parent_key", sa.String(300)),
        sa.Column("contact_number", sa.String(30)),
        sa.Column("contact_email", sa.String(200)),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("channel", sa.String(20)),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("reason_code", sa.String(40)),
        sa.Column("reason", sa.String(300)),
        sa.Column("approval_id", sa.BigInteger),
        sa.Column("invoice_snapshot", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("statement_id", sa.BigInteger),
        sa.Column("overdue_total", sa.Numeric(20, 2)),
        sa.Column("priority", sa.Integer, nullable=False, server_default="0"),
        sa.Column("scheduled_for", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("shadow", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("cycle_id", "group_key", "kind", name="uq_reminder_cycle_group_kind"),
    )
    op.create_index("ix_reminder_queue_cycle_id", "reminder_queue", ["cycle_id"])
    op.create_index("ix_reminder_queue_status", "reminder_queue", ["status"])
    op.create_table(
        "reminder_attempts",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("queue_id", sa.BigInteger, sa.ForeignKey("reminder_queue.id"), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=NOW),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("provider_message_id", sa.String(120)),
        sa.Column("http_status", sa.Integer),
        sa.Column("error_code", sa.String(60)),
        sa.Column("error_text", sa.String(500)),
        sa.Column("retry_at", sa.DateTime(timezone=True)),
        sa.Column("message_text", sa.Text),
        sa.Column("message_hash", sa.String(64)),
        sa.Column("dry_run", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_reminder_attempts_queue_id", "reminder_attempts", ["queue_id"])
    op.create_table(
        "reminder_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("queue_id", sa.BigInteger, sa.ForeignKey("reminder_queue.id"), nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("reason_code", sa.String(40)),
        sa.Column("detail", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("actor", sa.String(80), nullable=False, server_default="engine"),
        sa.Column("at", sa.DateTime(timezone=True), server_default=NOW),
    )
    op.create_index("ix_reminder_events_queue_id", "reminder_events", ["queue_id"])
    op.create_index("ix_reminder_events_event", "reminder_events", ["event"])
    op.create_index("ix_reminder_events_at", "reminder_events", ["at"])

    controls = [("kill_all", '{"on": false}'), ("kill_voice", '{"on": false}')]
    controls += [(f"pause.{c}", '{"on": false}') for c in CHANNELS]
    for key, value in controls:
        op.execute(
            sa.text("insert into engine_controls (key, value) values (:k, cast(:v as jsonb))").bindparams(
                k=key, v=value
            )
        )
    op.execute(
        "insert into feature_switches (key, mode, note, updated_by) values "
        "('wave4.reminders', 'n8n', 'Reminder engine: n8n sends today; shadow runs the backend beside it and sends nothing', 'migration')"
    )


def downgrade() -> None:
    op.execute("delete from feature_switches where key = 'wave4.reminders'")
    for table in (
        "reminder_events",
        "reminder_attempts",
        "reminder_queue",
        "engine_cycles",
        "engine_runs",
        "engine_schedule",
        "engine_controls",
    ):
        op.drop_table(table)
