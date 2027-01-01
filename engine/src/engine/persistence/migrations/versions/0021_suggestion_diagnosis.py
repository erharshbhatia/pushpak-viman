"""Store generated suggestion diagnoses."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0021_suggestion_diagnosis"
down_revision: str | None = "0020_unique_suggestion_route"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("graph_test_suggestion", sa.Column("diagnosis", JSONB), schema="engine")


def downgrade() -> None:
    op.drop_column("graph_test_suggestion", "diagnosis", schema="engine")
