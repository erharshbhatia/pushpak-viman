"""Store generated scenarios and fixtures and distinguish gate from explore checks."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0018_test_generation"
down_revision: str | None = "0017_prefetch_snapshot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_test_suggestion",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("graph_id", sa.Text, nullable=False),
        sa.Column("draft_revision", sa.Integer, nullable=False),
        sa.Column("spec_checksum", sa.Text, nullable=False),
        sa.Column("path_id", sa.Text, nullable=False),
        sa.Column("criterion", sa.Text, nullable=False),
        sa.Column("scenario", JSONB, nullable=False),
        sa.Column("fixture_ref", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("needs_model", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "id", name="pk_graph_test_suggestion"),
        sa.CheckConstraint(
            "status IN ('NEW', 'ACCEPTED', 'DISMISSED', 'UNDRIVABLE')",
            name=op.f("ck_graph_test_suggestion_status"),
        ),
        sa.CheckConstraint(
            "criterion IN ('EDGES', 'SIMPLE_PATHS')",
            name=op.f("ck_graph_test_suggestion_criterion"),
        ),
        schema="engine",
    )
    op.create_index(
        "ix_graph_test_suggestion_draft",
        "graph_test_suggestion",
        ["tenant_id", "graph_id", "spec_checksum", "id"],
        schema="engine",
    )
    op.create_table(
        "test_fixture",
        sa.Column("id", sa.Text, nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("base", sa.Text),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("covers", JSONB, nullable=False),
        sa.Column("origin", sa.Text, nullable=False),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False, server_default="1"),
        sa.PrimaryKeyConstraint("tenant_id", "id", name="pk_test_fixture"),
        sa.CheckConstraint(
            "origin IN ('HAND', 'GENERATED', 'DESCRIBED')", name=op.f("ck_test_fixture_origin")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_test_fixture_revision")),
        schema="engine",
    )
    op.add_column(
        "graph_check_run",
        sa.Column("kind", sa.Text, nullable=False, server_default="GATE"),
        schema="engine",
    )
    op.add_column(
        "graph_check_run",
        sa.Column("suggestion_ids", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        schema="engine",
    )
    op.create_check_constraint(
        op.f("ck_graph_check_run_kind"),
        "graph_check_run",
        "kind IN ('GATE', 'EXPLORE')",
        schema="engine",
    )


def downgrade() -> None:
    raise NotImplementedError("forward-only migration")
