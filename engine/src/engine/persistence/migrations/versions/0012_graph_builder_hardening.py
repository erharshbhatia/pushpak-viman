"""Graph builder hardening: check runs keyed by candidate checksum, with an
attempt count; retirement columns set together.

Revision ID: 0012_graph_builder_hardening
Revises: 0011_graph_builder
Create Date: 2026-09-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_graph_builder_hardening"
down_revision: str | None = "0011_graph_builder"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    _graph_retired_check()
    _check_run_candidate()
    _check_run_attempts()


def _graph_retired_check() -> None:
    # Also require the two retirement columns together on PUBLISHED rows. Every existing row
    # satisfies it: 0011's check already forces both on RETIRED rows, and nothing sets one
    # without the other.
    op.drop_constraint(op.f("ck_graph_retired"), "graph", type_="check", schema="engine")
    op.create_check_constraint(
        op.f("ck_graph_retired"),
        "graph",
        "(status = 'RETIRED') = (retired_at IS NOT NULL) "
        "AND (retired_at IS NULL) = (retired_by IS NULL)",
        schema="engine",
    )


def _check_run_candidate() -> None:
    # The checksum now covers the spec and the scenarios (`candidate_checksum`). A rename keeps
    # any stored value; such a run checked spec-only content, so it can no longer match a gate
    # computed over spec + scenarios, which is the safe outcome (the check is requested again).
    op.drop_index("ix_graph_check_run_latest", table_name="graph_check_run", schema="engine")
    op.alter_column(
        "graph_check_run",
        "spec_checksum",
        new_column_name="candidate_checksum",
        schema="engine",
    )
    op.create_index(
        "ix_graph_check_run_latest",
        "graph_check_run",
        ["tenant_id", "graph_id", "candidate_checksum", "draft_revision", "requested_at"],
        unique=False,
        schema="engine",
    )


def _check_run_attempts() -> None:
    # A run claimed before this migration counts as zero attempts.
    op.add_column(
        "graph_check_run",
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        schema="engine",
    )
    op.create_check_constraint(
        op.f("ck_graph_check_run_attempts"),
        "graph_check_run",
        "attempts >= 0",
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
