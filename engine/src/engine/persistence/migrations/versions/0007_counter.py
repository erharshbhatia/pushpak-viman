"""Generic counters: counter, counter_event — scoped counts with event dedupe.

Revision ID: 0007_counter
Revises: 0006_contact
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_counter"
down_revision: str | None = "0006_contact"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "counter",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("namespace", sa.Text(), nullable=False),
        sa.Column("subject_key", sa.Text(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_ref", sa.Text(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("count >= 0", name=op.f("ck_counter_count")),
        sa.PrimaryKeyConstraint("tenant_id", "namespace", "subject_key", name=op.f("pk_counter")),
        schema="engine",
    )
    op.create_table(
        "counter_event",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("namespace", sa.Text(), nullable=False),
        sa.Column("subject_key", sa.Text(), nullable=False),
        sa.Column("event_ref", sa.Text(), nullable=False),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "namespace", "subject_key"],
            ["engine.counter.tenant_id", "engine.counter.namespace", "engine.counter.subject_key"],
            name=op.f("fk_counter_event_counter"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "namespace", "subject_key", "event_ref", name=op.f("pk_counter_event")
        ),
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
