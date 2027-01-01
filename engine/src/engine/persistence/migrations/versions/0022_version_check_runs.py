"""Check runs of a published version's own tests: `graph_version`, and a draft
revision only for draft runs."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_version_check_runs"
down_revision: str | None = "0021_suggestion_diagnosis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("graph_check_run", sa.Column("graph_version", sa.Integer()), schema="engine")
    op.alter_column("graph_check_run", "draft_revision", nullable=True, schema="engine")
    op.create_check_constraint(
        op.f("ck_graph_check_run_one_target"),
        "graph_check_run",
        "(draft_revision IS NULL) <> (graph_version IS NULL)",
        schema="engine",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_graph_check_run_one_target"), "graph_check_run", type_="check", schema="engine"
    )
    op.execute("DELETE FROM engine.graph_check_run WHERE draft_revision IS NULL")
    op.alter_column("graph_check_run", "draft_revision", nullable=False, schema="engine")
    op.drop_column("graph_check_run", "graph_version", schema="engine")
