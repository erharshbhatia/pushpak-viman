"""Saved chats: a name and a view-only link for a stored conversation.

Revision ID: 0034_saved_chat
Revises: 0033_voice_terminal_reply
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_saved_chat"
down_revision: str | None = "0033_voice_terminal_reply"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_chat",
        sa.Column("saved_chat_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("share_token", sa.Text(), nullable=False),
        sa.Column("through_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("through_turn_id", sa.Uuid(), nullable=False),
        sa.Column("messages", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("saved_chat_id", name="pk_saved_chat"),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["engine.conversation.conversation_id"],
            name="fk_saved_chat_conversation_id_conversation",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "conversation_id", name="uq_saved_chat_conversation"),
        sa.UniqueConstraint("share_token", name="uq_saved_chat_share_token"),
        schema="engine",
    )
    op.create_index(
        "ix_saved_chat_updated", "saved_chat", ["tenant_id", "updated_at"], schema="engine"
    )
    op.create_index(
        "ix_conversation_recent",
        "conversation",
        ["tenant_id", "last_turn_at", "conversation_id"],
        schema="engine",
    )


def downgrade() -> None:
    op.drop_index("ix_conversation_recent", table_name="conversation", schema="engine")
    op.drop_index("ix_saved_chat_updated", table_name="saved_chat", schema="engine")
    op.drop_table("saved_chat", schema="engine")
