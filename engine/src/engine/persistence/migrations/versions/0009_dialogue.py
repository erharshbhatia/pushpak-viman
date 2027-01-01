"""Dialogue: conversation, conversation_state, turn, case_conversation, outbox; foreign
keys from traversal and model_call to them (turn_result.turn_id has
no foreign key so the runtime works without the conversation layer).

Revision ID: 0009_dialogue
Revises: 0008_model_call
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_dialogue"
down_revision: str | None = "0008_model_call"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def _fk(table: str, columns: list[str], target: str, name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        columns, [f"engine.{target}"], name=op.f(name), ondelete="RESTRICT"
    )


def upgrade() -> None:
    op.create_table(
        "conversation",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("started_at", _TS, nullable=False),
        sa.Column("last_turn_at", _TS, nullable=False),
        sa.Column("closed_at", _TS, nullable=True),
        sa.CheckConstraint("status IN ('OPEN', 'CLOSED')", name=op.f("ck_conversation_status")),
        sa.CheckConstraint("owner IN ('AUTOMATION', 'AGENT')", name=op.f("ck_conversation_owner")),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL)", name=op.f("ck_conversation_closed")
        ),
        _fk("conversation", ["contact_id"], "contact.contact_id", "fk_conversation_contact"),
        sa.PrimaryKeyConstraint("conversation_id", name=op.f("pk_conversation")),
        schema="engine",
    )
    op.create_index(
        "uq_conversation_open_per_contact",
        "conversation",
        ["contact_id"],
        unique=True,
        schema="engine",
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "conversation_state",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", _TS, nullable=True),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name=op.f("ck_conversation_state_lease"),
        ),
        _fk(
            "conversation_state",
            ["conversation_id"],
            "conversation.conversation_id",
            "fk_conversation_state_conversation",
        ),
        sa.PrimaryKeyConstraint("conversation_id", name=op.f("pk_conversation_state")),
        schema="engine",
    )
    op.create_table(
        "turn",
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("channel_msg_id", sa.Text(), nullable=True),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("understanding", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("processed_at", _TS, nullable=True),
        sa.CheckConstraint("direction IN ('IN', 'OUT')", name=op.f("ck_turn_direction")),
        sa.CheckConstraint(
            "direction = 'OUT' OR channel_msg_id IS NOT NULL", name=op.f("ck_turn_inbound_fields")
        ),
        sa.CheckConstraint(
            "direction = 'IN' OR (understanding IS NULL AND processed_at IS NULL)",
            name=op.f("ck_turn_outbound_fields"),
        ),
        _fk("turn", ["conversation_id"], "conversation.conversation_id", "fk_turn_conversation"),
        sa.PrimaryKeyConstraint("turn_id", name=op.f("pk_turn")),
        schema="engine",
    )
    op.create_index(
        "uq_turn_inbound_msg",
        "turn",
        ["tenant_id", "channel", "channel_msg_id"],
        unique=True,
        schema="engine",
        postgresql_where=sa.text("direction = 'IN'"),
    )
    op.create_index(
        "ix_turn_conversation_time",
        "turn",
        ["conversation_id", sa.text("created_at DESC")],
        unique=False,
        schema="engine",
    )
    op.create_index(
        "ix_turn_pending",
        "turn",
        ["conversation_id", "created_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("direction = 'IN' AND processed_at IS NULL"),
    )
    op.create_table(
        "case_conversation",
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("linked_at", _TS, nullable=False),
        _fk(
            "case_conversation",
            ["case_id"],
            "support_case.case_id",
            "fk_case_conversation_support_case",
        ),
        _fk(
            "case_conversation",
            ["conversation_id"],
            "conversation.conversation_id",
            "fk_case_conversation_conversation",
        ),
        sa.PrimaryKeyConstraint("case_id", "conversation_id", name=op.f("pk_case_conversation")),
        schema="engine",
    )
    op.create_index(
        "ix_case_conversation_conversation",
        "case_conversation",
        ["conversation_id"],
        unique=False,
        schema="engine",
    )
    op.create_table(
        "outbox",
        sa.Column("outbox_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("next_attempt_at", _TS, nullable=False),
        sa.Column("provider_msg_id", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("delivered_at", _TS, nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'DELIVERED', 'FAILED', 'DEAD')", name=op.f("ck_outbox_status")
        ),
        sa.CheckConstraint(
            "(status = 'DELIVERED') = (delivered_at IS NOT NULL)",
            name=op.f("ck_outbox_delivered"),
        ),
        _fk(
            "outbox", ["conversation_id"], "conversation.conversation_id", "fk_outbox_conversation"
        ),
        _fk("outbox", ["turn_id"], "turn.turn_id", "fk_outbox_turn"),
        sa.PrimaryKeyConstraint("outbox_id", name=op.f("pk_outbox")),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_outbox_dedupe"),
        schema="engine",
    )
    op.create_index(
        "ix_outbox_claim",
        "outbox",
        ["next_attempt_at"],
        unique=False,
        schema="engine",
        postgresql_where=sa.text("status IN ('PENDING', 'FAILED')"),
    )
    op.create_foreign_key(
        "fk_traversal_origin_conversation",
        "traversal",
        "conversation",
        ["origin_conversation_id"],
        ["conversation_id"],
        source_schema="engine",
        referent_schema="engine",
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_model_call_conversation",
        "model_call",
        "conversation",
        ["conversation_id"],
        ["conversation_id"],
        source_schema="engine",
        referent_schema="engine",
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    # Forward-only migrations.
    raise NotImplementedError("forward-only migration")
