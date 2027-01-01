"""Registry, case, traversal: graph, support_case, traversal, node_visit, traversal_wait,
traversal_signal, traversal_timer, turn_result.

Revision ID: 0002_registry_case_traversal
Revises: 0001_baseline
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_registry_case_traversal"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_by", sa.Text(), nullable=False),
        sa.CheckConstraint("kind IN ('ROOT', 'SUBGRAPH')", name=op.f("ck_graph_kind")),
        sa.CheckConstraint("status IN ('PUBLISHED', 'RETIRED')", name=op.f("ck_graph_status")),
        sa.CheckConstraint("version > 0", name=op.f("ck_graph_version")),
        sa.PrimaryKeyConstraint("tenant_id", "graph_id", "version", name=op.f("pk_graph")),
        schema="engine",
    )
    op.create_table(
        "support_case",
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("customer_ref", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("priority", sa.SmallInteger(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name=op.f("ck_support_case_closed")
        ),
        sa.CheckConstraint("owner IN ('AUTOMATION', 'AGENT')", name=op.f("ck_support_case_owner")),
        sa.CheckConstraint(
            "status IN ('OPEN', 'WAITING', 'RESOLVED', 'CLOSED')",
            name=op.f("ck_support_case_status"),
        ),
        sa.PrimaryKeyConstraint("case_id", name=op.f("pk_support_case")),
        schema="engine",
    )
    op.create_index(
        "ix_support_case_customer_open",
        "support_case",
        ["tenant_id", "customer_ref", "status"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("customer_ref IS NOT NULL AND status <> 'CLOSED'"),
    )
    op.create_table(
        "traversal",
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("origin_conversation_id", sa.Uuid(), nullable=True),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("graph_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("frame_stack", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status IN ('CANCELLED', 'COMPLETED', 'FAILED')) = (completed_at IS NOT NULL)",
            name=op.f("ck_traversal_terminal"),
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'AWAITING_INPUT', 'WAITING_EVENT', 'WAITING_TIMER', "
            "'WAITING_HUMAN', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name=op.f("ck_traversal_status"),
        ),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)", name=op.f("ck_traversal_lease")
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["engine.support_case.case_id"],
            name=op.f("fk_traversal_support_case"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "graph_id", "graph_version"],
            ["engine.graph.tenant_id", "engine.graph.graph_id", "engine.graph.version"],
            name=op.f("fk_traversal_graph"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("traversal_id", name=op.f("pk_traversal")),
        schema="engine",
    )
    op.create_index(
        "ix_traversal_active_graph",
        "traversal",
        ["tenant_id", "graph_id", "graph_version"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("NOT (status IN ('CANCELLED', 'COMPLETED', 'FAILED'))"),
    )
    op.create_index(
        "ix_traversal_case", "traversal", ["case_id", "status"], unique=False, schema="engine"
    )
    op.create_index(
        "ix_traversal_recovery",
        "traversal",
        ["lease_expires_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.create_index(
        "uq_traversal_open_per_case_graph",
        "traversal",
        ["case_id", "graph_id"],
        unique=True,
        schema="engine",
        postgresql_where=sa.text("NOT (status IN ('CANCELLED', 'COMPLETED', 'FAILED'))"),
    )
    op.create_table(
        "node_visit",
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("visit_seq", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("frame_depth", sa.SmallInteger(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("graph_version", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("node_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("edge_label", sa.Text(), nullable=True),
        sa.Column("to_node_id", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'YIELDED', 'WAITING', 'FAILED')",
            name=op.f("ck_node_visit_status"),
        ),
        sa.CheckConstraint(
            "(edge_label IS NULL) = (to_node_id IS NULL)", name=op.f("ck_node_visit_edge")
        ),
        sa.CheckConstraint("ended_at >= started_at", name=op.f("ck_node_visit_time")),
        sa.CheckConstraint("visit_seq > 0", name=op.f("ck_node_visit_seq")),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_node_visit_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("traversal_id", "visit_seq", name=op.f("pk_node_visit")),
        schema="engine",
    )
    op.create_table(
        "traversal_signal",
        sa.Column("signal_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_visit_seq", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('EVENT', 'HINT', 'TIMER_FIRED', 'AGENT_RELEASE', 'CANCEL')",
            name=op.f("ck_traversal_signal_kind"),
        ),
        sa.CheckConstraint(
            "(consumed_at IS NULL) = (consumed_visit_seq IS NULL)",
            name=op.f("ck_traversal_signal_consumed"),
        ),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_traversal_signal_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("signal_id", name=op.f("pk_traversal_signal")),
        sa.UniqueConstraint("traversal_id", "dedupe_key", name="uq_traversal_signal_dedupe"),
        schema="engine",
    )
    op.create_index(
        "ix_traversal_signal_pending",
        "traversal_signal",
        ["traversal_id", "received_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("consumed_at IS NULL"),
    )
    op.create_table(
        "traversal_timer",
        sa.Column("timer_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('WAIT', 'TIMEOUT', 'SLA', 'PROMPT_EXPIRY')",
            name=op.f("ck_traversal_timer_purpose"),
        ),
        sa.CheckConstraint(
            "fired_at IS NULL OR cancelled_at IS NULL", name=op.f("ck_traversal_timer_final")
        ),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_traversal_timer_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("timer_id", name=op.f("pk_traversal_timer")),
        schema="engine",
    )
    op.create_index(
        "ix_traversal_timer_due",
        "traversal_timer",
        ["due_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("fired_at IS NULL AND cancelled_at IS NULL"),
    )
    op.create_index(
        "uq_traversal_timer_active",
        "traversal_timer",
        ["traversal_id", "node_id", "purpose"],
        unique=True,
        schema="engine",
        postgresql_where=sa.text("fired_at IS NULL AND cancelled_at IS NULL"),
    )
    op.create_table(
        "traversal_wait",
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("event_source", sa.Text(), nullable=True),
        sa.Column("hint_sources", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind <> 'EVENT' OR event_source IS NOT NULL", name=op.f("ck_traversal_wait_event")
        ),
        sa.CheckConstraint(
            "kind IN ('EVENT', 'TIMER', 'HUMAN')", name=op.f("ck_traversal_wait_kind")
        ),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_traversal_wait_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("traversal_id", name=op.f("pk_traversal_wait")),
        schema="engine",
    )
    op.create_table(
        "turn_result",
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_turn_result_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("traversal_id", "turn_id", name=op.f("pk_turn_result")),
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
