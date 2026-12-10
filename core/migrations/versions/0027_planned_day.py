"""The client's planned contact day on each queue row, and sending Monday to Friday (Prince, 10 Dec 2026).

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

MON_FRI = "[0, 1, 2, 3, 4]"
TUE_FRI = "[1, 2, 3, 4]"


def upgrade() -> None:
    op.add_column("reminder_queue", sa.Column("planned_day", sa.Date(), nullable=True))
    op.add_column("reminder_queue", sa.Column("planned_by", sa.String(20), nullable=True))
    # the stored job days (seeded Wednesday to Friday) follow the new sending days
    op.execute(
        f"update engine_schedule set days = '{MON_FRI}'::jsonb where job in ('queue_build', 'text_release', 'voice_pump')"
    )
    op.execute(f"update engine_schedule set days = '{TUE_FRI}'::jsonb where job = 'quota_release'")


def downgrade() -> None:
    op.execute(
        "update engine_schedule set days = '[2, 3, 4]'::jsonb where job in ('queue_build', 'text_release', 'voice_pump')"
    )
    op.execute("update engine_schedule set days = '[3, 4]'::jsonb where job = 'quota_release'")
    op.drop_column("reminder_queue", "planned_by")
    op.drop_column("reminder_queue", "planned_day")
