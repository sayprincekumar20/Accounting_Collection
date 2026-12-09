"""Statements made on approval, and their copy in Google Drive.

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("statements", sa.Column("source", sa.String(20), nullable=False, server_default="confirm"))
    op.add_column("statements", sa.Column("drive_file_id", sa.String(100), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("statements", "drive_file_id")
    op.drop_column("statements", "source")
