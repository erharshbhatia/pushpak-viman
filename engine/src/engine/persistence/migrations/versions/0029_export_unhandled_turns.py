"""Unhandled turns in the traversal export: how far the inbound turns have been read,
and the index that finds the ones processed since.

Revision ID: 0029_export_unhandled_turns
Revises: 0028_traversal_export
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_export_unhandled_turns"
down_revision: str | None = "0028_traversal_export"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "traversal_export",
        sa.Column("turns_sent_until", sa.DateTime(timezone=True)),
        schema="engine",
    )
    op.add_column("traversal_export", sa.Column("turns_sent_id", sa.Uuid()), schema="engine")
    op.create_check_constraint(
        "ck_traversal_export_turns_sent",
        "traversal_export",
        "(turns_sent_until IS NULL) = (turns_sent_id IS NULL)",
        schema="engine",
    )
    op.create_index(
        "ix_turn_processed",
        "turn",
        ["tenant_id", "processed_at", "turn_id"],
        schema="engine",
        postgresql_where=sa.text("processed_at IS NOT NULL"),
    )


def downgrade() -> None:
    # Loses only the position: the next export reads every inbound turn again.
    op.drop_index("ix_turn_processed", table_name="turn", schema="engine")
    op.drop_constraint(
        "ck_traversal_export_turns_sent", "traversal_export", schema="engine", type_="check"
    )
    op.drop_column("traversal_export", "turns_sent_id", schema="engine")
    op.drop_column("traversal_export", "turns_sent_until", schema="engine")
