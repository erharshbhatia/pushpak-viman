"""Associate trusted messaging channel sessions with engine conversations."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_channel_sessions"
down_revision: str | None = "0024_objectives"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversation", sa.Column("channel_session_id", sa.Uuid()), schema="engine")
    op.add_column(
        "conversation",
        sa.Column("channel_session_received_at", sa.DateTime(timezone=True)),
        schema="engine",
    )
    op.create_unique_constraint(
        op.f("uq_conversation_tenant_id_channel_session_id"),
        "conversation",
        ["tenant_id", "channel_session_id"],
        schema="engine",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("uq_conversation_tenant_id_channel_session_id"),
        "conversation",
        type_="unique",
        schema="engine",
    )
    op.drop_column("conversation", "channel_session_received_at", schema="engine")
    op.drop_column("conversation", "channel_session_id", schema="engine")
