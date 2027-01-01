"""Send every traversal again, so the stored ones get `active_until` too.

Revision ID: 0032_resend_traversals
Revises: 0031_notice_chat_status
Create Date: 2026-12-28
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032_resend_traversals"
down_revision: str | None = "0031_notice_chat_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The turns' own position stays: nothing about them changed."""
    op.execute("UPDATE engine.traversal_export SET sent_until = NULL, sent_id = NULL")


def downgrade() -> None:
    """Nothing to undo: the receiver replaces what it is sent again."""
