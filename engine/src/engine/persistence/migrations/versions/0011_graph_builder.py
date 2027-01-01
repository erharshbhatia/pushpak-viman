"""Graph builder: graph columns, graph_draft, graph_active, graph_check_run,
graph_event.

Revision ID: 0011_graph_builder
Revises: 0010_events_humans
Create Date: 2026-09-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_graph_builder"
down_revision: str | None = "0010_events_humans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())
_KIND = "kind IN ('ROOT', 'SUBGRAPH')"


def upgrade() -> None:
    _extend_graph()
    _graph_draft()
    _graph_active()
    _graph_check_run()
    _graph_event()


def _extend_graph() -> None:
    op.add_column("graph", sa.Column("layout", _JSONB, nullable=True), schema="engine")
    op.add_column(
        "graph",
        sa.Column("scenarios", _JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False),
        schema="engine",
    )
    op.add_column("graph", sa.Column("retired_at", _TS, nullable=True), schema="engine")
    op.add_column("graph", sa.Column("retired_by", sa.Text(), nullable=True), schema="engine")
    # No row is RETIRED before this migration, so the constraint holds for existing data.
    op.create_check_constraint(
        op.f("ck_graph_retired"),
        "graph",
        "(status = 'RETIRED') = (retired_at IS NOT NULL AND retired_by IS NOT NULL)",
        schema="engine",
    )


def _graph_draft() -> None:
    op.create_table(
        "graph_draft",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("spec", _JSONB, nullable=False),
        sa.Column("layout", _JSONB, nullable=True),
        sa.Column("scenarios", _JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.Column("updated_by", sa.Text(), nullable=False),
        sa.CheckConstraint(_KIND, name=op.f("ck_graph_draft_kind")),
        sa.CheckConstraint("revision > 0", name=op.f("ck_graph_draft_revision")),
        sa.PrimaryKeyConstraint("tenant_id", "graph_id", name=op.f("pk_graph_draft")),
        schema="engine",
    )


def _graph_active() -> None:
    op.create_table(
        "graph_active",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("activated_at", _TS, nullable=False),
        sa.Column("activated_by", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "graph_id", "version"],
            ["engine.graph.tenant_id", "engine.graph.graph_id", "engine.graph.version"],
            name=op.f("fk_graph_active_graph"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "graph_id", name=op.f("pk_graph_active")),
        schema="engine",
    )


def _graph_check_run() -> None:
    op.create_table(
        "graph_check_run",
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("spec_checksum", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("requested_at", _TS, nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", _TS, nullable=True),
        sa.Column("started_at", _TS, nullable=True),
        sa.Column("finished_at", _TS, nullable=True),
        sa.Column("report", _JSONB, nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'PASSED', 'FAILED', 'ERROR')",
            name=op.f("ck_graph_check_run_status"),
        ),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name=op.f("ck_graph_check_run_lease"),
        ),
        sa.CheckConstraint(
            "status <> 'RUNNING' OR lease_owner IS NOT NULL",
            name=op.f("ck_graph_check_run_running"),
        ),
        sa.CheckConstraint(
            "(status IN ('ERROR', 'FAILED', 'PASSED')) = (finished_at IS NOT NULL)",
            name=op.f("ck_graph_check_run_finished"),
        ),
        sa.PrimaryKeyConstraint("check_id", name=op.f("pk_graph_check_run")),
        schema="engine",
    )
    op.create_index(
        "ix_graph_check_run_claimable",
        "graph_check_run",
        ["requested_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status IN ('PENDING', 'RUNNING')"),
    )
    op.create_index(
        "ix_graph_check_run_latest",
        "graph_check_run",
        ["tenant_id", "graph_id", "draft_revision", "requested_at"],
        unique=False,
        schema="engine",
    )


def _graph_event() -> None:
    op.create_table(
        "graph_event",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("at", _TS, nullable=False),
        sa.Column("details", _JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('DRAFT_CREATED', 'DRAFT_SAVED', 'DRAFT_DELETED', 'CHECK_REQUESTED', "
            "'CHECK_FINISHED', 'PUBLISHED', 'ACTIVATED', 'RETIRED', 'IMPORTED')",
            name=op.f("ck_graph_event_kind"),
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_graph_event")),
        schema="engine",
    )
    op.create_index(
        "ix_graph_event_graph",
        "graph_event",
        ["tenant_id", "graph_id", "at"],
        unique=False,
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
