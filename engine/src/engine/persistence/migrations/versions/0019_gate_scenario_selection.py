"""Persist selected scenario IDs for subset GATE checks."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0019_gate_scenario_selection"
down_revision: str | None = "0018_test_generation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "graph_check_run",
        sa.Column("scenario_ids", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        schema="engine",
    )


def downgrade() -> None:
    op.drop_column("graph_check_run", "scenario_ids", schema="engine")
