"""Conversation-scoped prefetch snapshots."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0017_prefetch_snapshot"
down_revision: str | None = "0016_wake_failures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prefetch_snapshot",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("sections", JSONB(), nullable=False),
        sa.Column("invalidated", ARRAY(sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("conversation_id", name="pk_prefetch_snapshot"),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["engine.conversation.conversation_id"],
            ondelete="CASCADE",
            name="fk_prefetch_snapshot_conversation",
        ),
        schema="engine",
    )


def downgrade() -> None:
    raise NotImplementedError("forward-only migration")
