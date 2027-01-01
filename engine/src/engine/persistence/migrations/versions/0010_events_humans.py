"""Events and humans: event_inbox, human_task, human_task_note.

Revision ID: 0010_events_humans
Revises: 0009_dialogue
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_events_humans"
down_revision: str | None = "0009_dialogue"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_ACTIVE = sa.text("status IN ('OPEN', 'CLAIMED')")


def _fk(columns: list[str], target: str, name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        columns, [f"engine.{target}"], name=op.f(name), ondelete="RESTRICT"
    )


def upgrade() -> None:
    _event_inbox()
    _human_task()
    _human_task_note()


def _event_inbox() -> None:
    op.create_table(
        "event_inbox",
        sa.Column("inbox_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("correlation_key", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("received_at", _TS, nullable=False),
        sa.Column("matched_at", _TS, nullable=True),
        sa.Column("expires_at", _TS, nullable=False),
        sa.CheckConstraint("kind IN ('AUTHORITATIVE', 'HINT')", name=op.f("ck_event_inbox_kind")),
        sa.CheckConstraint(
            "status IN ('RECEIVED', 'MATCHED', 'UNMATCHED', 'EXPIRED')",
            name=op.f("ck_event_inbox_status"),
        ),
        sa.CheckConstraint(
            "(status = 'MATCHED') = (traversal_id IS NOT NULL AND matched_at IS NOT NULL)",
            name=op.f("ck_event_inbox_matched"),
        ),
        _fk(["traversal_id"], "traversal.traversal_id", "fk_event_inbox_traversal"),
        sa.PrimaryKeyConstraint("inbox_id", name=op.f("pk_event_inbox")),
        sa.UniqueConstraint("tenant_id", "source", "event_id", name=op.f("uq_event_inbox_event")),
        schema="engine",
    )
    op.create_index(
        "ix_event_inbox_unmatched",
        "event_inbox",
        ["tenant_id", "source", "correlation_key"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status = 'UNMATCHED'"),
    )
    op.create_index(
        "ix_event_inbox_expiry",
        "event_inbox",
        ["expires_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status = 'UNMATCHED'"),
    )


def _human_task() -> None:
    op.create_table(
        "human_task",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("traversal_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("queue", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("assignee", sa.Text(), nullable=True),
        sa.Column("reason_codes", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("package", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("sla_due_at", _TS, nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("claimed_at", _TS, nullable=True),
        sa.Column("released_at", _TS, nullable=True),
        sa.CheckConstraint(
            "status IN ('OPEN', 'CLAIMED', 'RELEASED', 'CANCELLED')",
            name=op.f("ck_human_task_status"),
        ),
        sa.CheckConstraint(
            "status <> 'CLAIMED' OR (assignee IS NOT NULL AND claimed_at IS NOT NULL)",
            name=op.f("ck_human_task_claimed"),
        ),
        sa.CheckConstraint(
            "(status = 'RELEASED') = (released_at IS NOT NULL AND outcome IS NOT NULL)",
            name=op.f("ck_human_task_released"),
        ),
        _fk(["case_id"], "support_case.case_id", "fk_human_task_case"),
        _fk(["traversal_id"], "traversal.traversal_id", "fk_human_task_traversal"),
        _fk(["conversation_id"], "conversation.conversation_id", "fk_human_task_conversation"),
        sa.PrimaryKeyConstraint("task_id", name=op.f("pk_human_task")),
        schema="engine",
    )
    op.create_index(
        "uq_human_task_active_per_traversal",
        "human_task",
        ["traversal_id"],
        unique=True,
        schema="engine",
        postgresql_where=_ACTIVE,
    )
    op.create_index(
        "ix_human_task_queue",
        "human_task",
        ["tenant_id", "queue", "sla_due_at"],
        unique=False,
        schema="engine",
        postgresql_where=_ACTIVE,
    )


def _human_task_note() -> None:
    op.create_table(
        "human_task_note",
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", _TS, nullable=False),
        _fk(["task_id"], "human_task.task_id", "fk_human_task_note_task"),
        sa.PrimaryKeyConstraint("note_id", name=op.f("pk_human_task_note")),
        schema="engine",
    )
    op.create_index(
        "ix_human_task_note_task",
        "human_task_note",
        ["task_id", "created_at"],
        unique=False,
        schema="engine",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
