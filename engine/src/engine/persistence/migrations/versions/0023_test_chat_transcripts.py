"""Saved test chat transcripts: one row per ended preview, kept for the retention."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0023_test_chat_transcripts"
down_revision: str | None = "0022_version_check_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "test_chat_transcript",
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("preview_id", sa.Uuid, nullable=False),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("target_kind", sa.Text, nullable=False),
        sa.Column("graph_id", sa.Text, nullable=False),
        sa.Column("target_ref", sa.Text, nullable=False),
        sa.Column("active", JSONB, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("fixture", sa.Text),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_reason", sa.Text, nullable=False),
        sa.Column("turns", sa.Integer, nullable=False),
        sa.Column("entries", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "preview_id", name="pk_test_chat_transcript"),
        sa.CheckConstraint(
            "mode IN ('preview', 'connected')", name=op.f("ck_test_chat_transcript_mode")
        ),
        sa.CheckConstraint(
            "target_kind IN ('draft', 'version')",
            name=op.f("ck_test_chat_transcript_target_kind"),
        ),
        sa.CheckConstraint(
            "end_reason IN ('closed', 'expired', 'shutdown')",
            name=op.f("ck_test_chat_transcript_end_reason"),
        ),
        sa.CheckConstraint("turns >= 0", name=op.f("ck_test_chat_transcript_turns")),
        schema="engine",
    )
    op.create_index(
        "ix_test_chat_transcript_ended",
        "test_chat_transcript",
        ["tenant_id", "ended_at"],
        schema="engine",
    )


def downgrade() -> None:
    op.drop_index("ix_test_chat_transcript_ended", "test_chat_transcript", schema="engine")
    op.drop_table("test_chat_transcript", schema="engine")
