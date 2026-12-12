"""Bounce checks every 30 minutes from 06:30 to 19:30 (was once a day at 06:30), so a bounced reminder email falls back to
Viber, SMS or WhatsApp the same day (Prince, 12 Dec 2026). Only a schedule still on the old default is changed; whether
the job is on or off is kept.

Revision ID: 0030
Revises: 0029
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE engine_schedule SET end_time = '19:30', every_minutes = 30 "
            "WHERE job = 'bounce_watch' AND start_time = '06:30' AND end_time = '06:40' AND every_minutes = 600"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE engine_schedule SET end_time = '06:40', every_minutes = 600 "
            "WHERE job = 'bounce_watch' AND start_time = '06:30' AND end_time = '19:30' AND every_minutes = 30"
        )
    )
