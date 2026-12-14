"""n8n is retired (14 Dec 2026): the eight switch rows no code reads are removed, so the switch list shows only the
switches that decide something. The reminder engine's note no longer says that n8n sends.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

UNUSED = (
    "wave1.contact_commands",
    "wave1.reminders",
    "wave3.timers",
    "wave4.email",
    "wave4.sms",
    "wave4.viber",
    "wave4.voice",
    "wave4.whatsapp",
)


def upgrade() -> None:
    op.get_bind().execute(
        sa.text("delete from feature_switches where key = any(:keys)"), {"keys": list(UNUSED)}
    )
    op.execute(
        "update feature_switches set note = 'Reminder engine: texts and Grace calls for approved clients' "
        "where key = 'wave4.reminders'"
    )


def downgrade() -> None:
    pass  # the removed rows were labels only; nothing reads them
