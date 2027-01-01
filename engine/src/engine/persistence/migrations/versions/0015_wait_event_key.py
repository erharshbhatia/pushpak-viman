"""Signals and event waits carry the correlation key.

`traversal_signal.correlation_key` is the reference an `EVENT`/`HINT` carried;
`traversal_wait.event_key` is the evaluated `WAIT_EVENT.key`. A wait with a key takes only the
event for that key; rows without one (every existing row, unkeyed waits) still match by source.

Revision ID: 0015_wait_event_key
Revises: 0014_version_note
Create Date: 2026-11-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_wait_event_key"
down_revision: str | None = "0014_version_note"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "traversal_signal", sa.Column("correlation_key", sa.Text(), nullable=True), schema="engine"
    )
    op.add_column(
        "traversal_wait", sa.Column("event_key", sa.Text(), nullable=True), schema="engine"
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
