"""Store one test suggestion per draft route and coverage criterion."""

from collections.abc import Sequence

from alembic import op

revision: str = "0020_unique_suggestion_route"
down_revision: str | None = "0019_gate_scenario_selection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM engine.graph_test_suggestion AS suggestion
        USING (
            SELECT tenant_id, id, row_number() OVER (
                PARTITION BY tenant_id, graph_id, spec_checksum, criterion, path_id
                ORDER BY CASE status WHEN 'ACCEPTED' THEN 0 WHEN 'DISMISSED' THEN 1 ELSE 2 END,
                         id DESC
            ) AS rank
            FROM engine.graph_test_suggestion
        ) AS duplicates
        WHERE suggestion.tenant_id = duplicates.tenant_id AND suggestion.id = duplicates.id
            AND duplicates.rank > 1
        """
    )
    op.create_unique_constraint(
        "uq_graph_test_suggestion_route",
        "graph_test_suggestion",
        ["tenant_id", "graph_id", "spec_checksum", "criterion", "path_id"],
        schema="engine",
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_graph_test_suggestion_route", "graph_test_suggestion", schema="engine", type_="unique"
    )
