"""Reserve one final outbound reply per voice call.

Revision ID: 0033_voice_terminal_reply
Revises: 0032_resend_traversals
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033_voice_terminal_reply"
down_revision: str | None = "0032_resend_traversals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "voice_terminal_reply",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("call_id", sa.Text(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "call_id", name="pk_voice_terminal_reply"),
        schema="engine",
    )


def downgrade() -> None:
    op.drop_table("voice_terminal_reply", schema="engine")
