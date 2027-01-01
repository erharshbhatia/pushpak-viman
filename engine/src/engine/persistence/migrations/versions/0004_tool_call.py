"""Tool calls: tool_call — the ACT protocol's intent log and call evidence.

Revision ID: 0004_tool_call
Revises: 0003_decision
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_tool_call"
down_revision: str | None = "0003_decision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tool_call",
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("visit_seq", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column("op_class", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_category", sa.Text(), nullable=True),
        sa.Column("business_reason", sa.Text(), nullable=True),
        sa.Column("downstream_ref", sa.Text(), nullable=True),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "op_class IN ('READ', 'WRITE_IDEMPOTENT', 'WRITE_RECONCILABLE', 'WRITE_UNSAFE')",
            name=op.f("ck_tool_call_class"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'FAILED', 'UNKNOWN')",
            name=op.f("ck_tool_call_status"),
        ),
        sa.CheckConstraint(
            "(op_class = 'READ') = (idempotency_key IS NULL)", name=op.f("ck_tool_call_key")
        ),
        sa.CheckConstraint(
            "(status = 'PENDING') = (completed_at IS NULL)", name=op.f("ck_tool_call_done")
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR error_category IS NOT NULL", name=op.f("ck_tool_call_error")
        ),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_tool_call_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("tool_call_id", name=op.f("pk_tool_call")),
        schema="engine",
    )
    op.create_index(
        "uq_tool_call_idempotency",
        "tool_call",
        ["tenant_id", "idempotency_key"],
        unique=True,
        schema="engine",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_tool_call_traversal",
        "tool_call",
        ["traversal_id", "visit_seq"],
        unique=False,
        schema="engine",
    )
    op.create_index(
        "ix_tool_call_unresolved",
        "tool_call",
        ["tenant_id", "started_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status IN ('PENDING', 'UNKNOWN')"),
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
