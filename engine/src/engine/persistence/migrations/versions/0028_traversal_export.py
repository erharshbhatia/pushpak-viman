"""Traversal export: how far each tenant's export has come, and the index that finds
the traversals changed since.

Revision ID: 0028_traversal_export
Revises: 0027_traversal_notice
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_traversal_export"
down_revision: str | None = "0027_traversal_notice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "traversal_export",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_until", sa.DateTime(timezone=True)),
        sa.Column("sent_id", sa.Uuid()),
        sa.PrimaryKeyConstraint("tenant_id", name="pk_traversal_export"),
        sa.CheckConstraint(
            "(sent_until IS NULL) = (sent_id IS NULL)", name="ck_traversal_export_sent"
        ),
        schema="engine",
    )
    op.create_index(
        "ix_traversal_updated",
        "traversal",
        ["tenant_id", "updated_at", "traversal_id"],
        schema="engine",
    )


def downgrade() -> None:
    # Loses only the position: the next export sends every traversal again.
    op.drop_index("ix_traversal_updated", table_name="traversal", schema="engine")
    op.drop_table("traversal_export", schema="engine")
