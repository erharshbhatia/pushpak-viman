"""Correlations: correlation — external reference → waiting traversal.

Revision ID: 0005_correlation
Revises: 0004_tool_call
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_correlation"
down_revision: str | None = "0004_tool_call"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "correlation",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("correlation_key", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_correlation_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "source", "correlation_key", name=op.f("pk_correlation")
        ),
        schema="engine",
    )
    op.create_index(
        "ix_correlation_traversal", "correlation", ["traversal_id"], unique=False, schema="engine"
    )
    op.create_index(
        "ix_correlation_expiry", "correlation", ["expires_at"], unique=False, schema="engine"
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
