"""Consecutive failed wakes are counted on the traversal.

`traversal.wake_failures` counts the wakes in a row that raised; every checkpoint resets it. At
`runtime.max_wake_failures` the traversal fails with `WAKE_FAILED_REPEATEDLY`. Existing rows
start at 0.

Revision ID: 0016_wake_failures
Revises: 0015_wait_event_key
Create Date: 2026-11-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_wake_failures"
down_revision: str | None = "0015_wait_event_key"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "traversal",
        sa.Column("wake_failures", sa.SmallInteger(), nullable=False, server_default="0"),
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
