"""Traversal notices carry the chat status an ending states. Nullable: older notices,
endings that state none, failures, cancels and handoffs have no value.

Revision ID: 0031_notice_chat_status
Revises: 0030_cleaned_turns
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_notice_chat_status"
down_revision: str | None = "0030_cleaned_turns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("traversal_notice", sa.Column("chat_status", sa.Text()), schema="engine")


def downgrade() -> None:
    # Unsent notices lose their chat status; the receiver then decides from the outcome code.
    op.drop_column("traversal_notice", "chat_status", schema="engine")
