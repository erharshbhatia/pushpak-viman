"""Traversal notices: endings and handoffs a connector is told about,
written in the unit of work of the ending and sent by a worker with retries.

Revision ID: 0027_traversal_notice
Revises: 0026_value_reading_purpose
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_traversal_notice"
down_revision: str | None = "0026_value_reading_purpose"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "traversal_notice",
        sa.Column("notice_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=False),
        sa.Column("graph_version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("end_status", sa.Text()),
        sa.Column("outcome", sa.Text()),
        sa.Column("reason", sa.Text()),
        sa.Column("conversation_id", sa.Uuid()),
        sa.Column("channel", sa.Text()),
        sa.Column("turn_session_id", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("notice_id", name="pk_traversal_notice"),
        sa.ForeignKeyConstraint(
            ["traversal_id"],
            ["engine.traversal.traversal_id"],
            ondelete="RESTRICT",
            name="fk_traversal_notice_traversal",
        ),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_traversal_notice_dedupe"),
        sa.CheckConstraint("kind IN ('ENDED', 'HANDED_OFF')", name="ck_traversal_notice_kind"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'SENT', 'FAILED', 'DEAD')", name="ck_traversal_notice_status"
        ),
        sa.CheckConstraint(
            "(kind = 'ENDED') = (end_status IS NOT NULL)"
            " AND (end_status IS NULL OR end_status IN ('COMPLETED', 'FAILED', 'CANCELLED'))",
            name="ck_traversal_notice_end_status",
        ),
        sa.CheckConstraint(
            "(status = 'SENT') = (sent_at IS NOT NULL)", name="ck_traversal_notice_sent"
        ),
        schema="engine",
    )
    op.create_index(
        "ix_traversal_notice_claim",
        "traversal_notice",
        ["next_attempt_at"],
        schema="engine",
        postgresql_where=sa.text("status IN ('PENDING', 'FAILED')"),
    )
    op.create_index(
        "ix_traversal_notice_traversal", "traversal_notice", ["traversal_id"], schema="engine"
    )


def downgrade() -> None:
    # Drops unsent notices with the table; the engine keeps working without it.
    op.drop_index("ix_traversal_notice_traversal", table_name="traversal_notice", schema="engine")
    op.drop_index("ix_traversal_notice_claim", table_name="traversal_notice", schema="engine")
    op.drop_table("traversal_notice", schema="engine")
