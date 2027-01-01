"""Take offline and builder translation: `graph_event.kind` gains `DEACTIVATED`,
`model_call.purpose` gains `TRANSLATION` (the builder's translation calls are logged, not stored,
but the enumeration has one definition).

Both checks only widen, so every existing row satisfies them.

Revision ID: 0013_take_offline_translation
Revises: 0012_graph_builder_hardening
Create Date: 2026-10-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_take_offline_translation"
down_revision: str | None = "0012_graph_builder_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRAPH_EVENT_KINDS = (
    "'DRAFT_CREATED', 'DRAFT_SAVED', 'DRAFT_DELETED', 'CHECK_REQUESTED', 'CHECK_FINISHED', "
    "'PUBLISHED', 'ACTIVATED', 'DEACTIVATED', 'RETIRED', 'IMPORTED'"
)
MODEL_CALL_PURPOSES = "'UNDERSTANDING', 'EXTRACT', 'AGENT', 'PHRASING', 'TRANSLATION'"


def upgrade() -> None:
    _replace_check("graph_event", "kind", GRAPH_EVENT_KINDS)
    _replace_check("model_call", "purpose", MODEL_CALL_PURPOSES)


def _replace_check(table: str, column: str, values: str) -> None:
    name = op.f(f"ck_{table}_{column}")
    op.drop_constraint(name, table, type_="check", schema="engine")
    op.create_check_constraint(name, table, f"{column} IN ({values})", schema="engine")


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
