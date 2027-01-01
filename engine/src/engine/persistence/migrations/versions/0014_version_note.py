"""Version note: `graph.note`, the publisher's optional change note (1 to 500 characters,
checked by the builder API), shown in the version list and carried by the `PUBLISHED` event.

Nullable, so every existing row (imports, previews, earlier publishes) stays valid without it.
It is not part of the checksum.

Revision ID: 0014_version_note
Revises: 0013_take_offline_translation
Create Date: 2026-10-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_version_note"
down_revision: str | None = "0013_take_offline_translation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("graph", sa.Column("note", sa.Text(), nullable=True), schema="engine")


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
