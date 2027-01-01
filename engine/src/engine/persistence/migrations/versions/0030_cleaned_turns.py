"""The index that finds the replies that had something hidden.

Revision ID: 0030_cleaned_turns
Revises: 0029_export_unhandled_turns
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_cleaned_turns"
down_revision: str | None = "0029_export_unhandled_turns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_turn_cleaned",
        "turn",
        ["tenant_id", "created_at", "turn_id"],
        schema="engine",
        postgresql_where=sa.text("direction = 'OUT' AND (content -> 'hidden') IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_turn_cleaned", table_name="turn", schema="engine")
