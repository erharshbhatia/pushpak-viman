"""Baseline: create schema `engine` (its Alembic version table lives there too).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-09-27
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS engine")


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
