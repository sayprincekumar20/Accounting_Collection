"""AI assistant conversations and memory (Prince, 22 Dec 2026).

Conversations move from the browser to the backend. Phase 1 owner = the team login (admin, ar); the columns
owner_type / team_id / department_id / employee_id / visibility let employee logins come later without a redesign.
Business memory (scope 'business') is global and separate from conversation summaries (scope 'summary').
Deleting a conversation cascades to its messages, context state and summary; memory events keep no message text.

Revision ID: 0036
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_conversations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_type", sa.String(12), nullable=False),
        sa.Column("owner_id", sa.String(80), nullable=False),
        sa.Column("team_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("department_id", sa.String(40)),
        sa.Column("employee_id", sa.String(80)),
        sa.Column("visibility", sa.String(12), nullable=False, server_default="owner"),
        sa.Column("created_by", sa.String(80), nullable=False, server_default=""),
        sa.Column("title", sa.String(200), nullable=False, server_default="New conversation"),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("message_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("owner_type in ('team','employee')", name="ck_assistant_conv_owner_type"),
        sa.CheckConstraint(
            "visibility in ('owner','team','department')", name="ck_assistant_conv_visibility"
        ),
        sa.CheckConstraint("status in ('active','archived')", name="ck_assistant_conv_status"),
    )
    op.create_index(
        "ix_assistant_conv_owner",
        "assistant_conversations",
        ["owner_type", "owner_id", "status", "updated_at"],
    )
    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "conversation_id",
            UUID(as_uuid=True),
            sa.ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text, nullable=False, server_default=""),
        sa.Column("meta", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("conversation_id", "seq", name="uq_assistant_messages_seq"),
        sa.CheckConstraint("role in ('user','assistant')", name="ck_assistant_messages_role"),
    )
    op.create_table(
        "assistant_context_state",
        sa.Column(
            "conversation_id",
            UUID(as_uuid=True),
            sa.ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("focus_client", sa.String(200), nullable=False, server_default=""),
        sa.Column("working_set", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("filters", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_tools", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "assistant_memory",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("scope", sa.String(12), nullable=False),
        sa.Column(
            "conversation_id",
            UUID(as_uuid=True),
            sa.ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
        ),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("content", sa.Text, nullable=False, server_default=""),
        sa.Column("covers_through_seq", sa.Integer, nullable=False, server_default="0"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(80), nullable=False, server_default=""),
        sa.Column("updated_by", sa.String(80), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "(scope = 'summary' and conversation_id is not null) or (scope = 'business' and conversation_id is null)",
            name="ck_assistant_memory_scope",
        ),
    )
    op.create_index(
        "uq_assistant_memory_summary",
        "assistant_memory",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'summary'"),
    )
    op.create_table(
        "assistant_memory_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("actor", sa.String(80), nullable=False, server_default=""),
        sa.Column("owner_type", sa.String(12), nullable=False, server_default=""),
        sa.Column("owner_id", sa.String(80), nullable=False, server_default=""),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column(
            "conversation_id", sa.String(36)
        ),  # no foreign key: the record outlives a deleted conversation
        sa.Column("memory_id", sa.BigInteger),
        sa.Column("detail", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index(
        "ix_assistant_memory_events_owner", "assistant_memory_events", ["owner_type", "owner_id", "at"]
    )


def downgrade() -> None:
    op.drop_index("ix_assistant_memory_events_owner", table_name="assistant_memory_events")
    op.drop_table("assistant_memory_events")
    op.drop_index("uq_assistant_memory_summary", table_name="assistant_memory")
    op.drop_table("assistant_memory")
    op.drop_table("assistant_context_state")
    op.drop_table("assistant_messages")
    op.drop_index("ix_assistant_conv_owner", table_name="assistant_conversations")
    op.drop_table("assistant_conversations")
