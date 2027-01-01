"""Model audit: model_call.

The foreign key on `conversation_id` is added by 0009_dialogue, which creates
`conversation`.

Revision ID: 0008_model_call
Revises: 0007_counter
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_model_call"
down_revision: str | None = "0007_counter"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_call",
        sa.Column("model_call_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=True),
        sa.Column("visit_seq", sa.Integer(), nullable=True),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("turn_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_ref", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("stop_reason", sa.Text(), nullable=False),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('UNDERSTANDING', 'EXTRACT', 'AGENT', 'PHRASING')",
            name=op.f("ck_model_call_purpose"),
        ),
        sa.CheckConstraint(
            "traversal_id IS NOT NULL OR conversation_id IS NOT NULL",
            name=op.f("ck_model_call_owner"),
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cache_read_tokens >= 0 "
            "AND cache_write_tokens >= 0",
            name=op.f("ck_model_call_tokens"),
        ),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            name=op.f("fk_model_call_traversal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("model_call_id", name=op.f("pk_model_call")),
        schema="engine",
    )
    op.create_index(
        "ix_model_call_traversal",
        "model_call",
        ["traversal_id", "visit_seq"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("traversal_id IS NOT NULL"),
    )
    op.create_index(
        "ix_model_call_conversation",
        "model_call",
        ["conversation_id", "created_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("conversation_id IS NOT NULL"),
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
