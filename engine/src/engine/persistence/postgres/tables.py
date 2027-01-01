"""SQLAlchemy Core metadata for schema `engine`: the single source of the schema.

A new table is added here together with an Alembic migration, a mapper, a
memory twin, and a contract suite.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from engine.domain.case import CaseOwner, CaseStatus
from engine.domain.contact import ContactChannel, LinkSource
from engine.domain.conversation import (
    ConversationOwner,
    ConversationStatus,
    OutboxStatus,
    TurnDirection,
)
from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_check import FINAL_CHECK_STATUSES, CheckRunStatus
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import GraphKindName, GraphStatus
from engine.domain.graph_test_suggestion import SuggestionStatus
from engine.domain.human_task import HumanTaskStatus
from engine.domain.inbox import EventKind, InboxStatus
from engine.domain.model_call import ModelPurpose
from engine.domain.outcome import END_STATUSES
from engine.domain.preview import TargetKind, TestChatMode
from engine.domain.signal import SignalKind
from engine.domain.test_chat_transcript import TranscriptEnd
from engine.domain.test_fixture import FixtureOrigin
from engine.domain.timer import TimerPurpose
from engine.domain.tool_call import ToolCallStatus, ToolOpClass
from engine.domain.traversal import TERMINAL_STATUSES, TraversalStatus
from engine.domain.traversal_notice import NoticeKind, NoticeStatus
from engine.domain.visit import VisitStatus
from engine.domain.wait import WaitKind

SCHEMA = "engine"

# Constraint names are predictable and stable across environments.
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(referred_table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}

metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)


# --- registry, case, traversal --------------------------------


def _one_of(column: str, values: Iterable[str]) -> str:
    """`CHECK` body listing a domain enumeration (one definition)."""
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({listed})"


_TERMINAL = _one_of("status", sorted(TERMINAL_STATUSES))
_LIVE_TIMER = "fired_at IS NULL AND cancelled_at IS NULL"


def _ts(name: str, *, nullable: bool = False) -> Column[Any]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


graph = Table(
    "graph",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("checksum", Text, nullable=False),
    Column("spec", JSONB, nullable=False),
    _ts("published_at"),
    Column("published_by", Text, nullable=False),
    # Builder layout, published scenarios, retirement.
    Column("layout", JSONB),
    Column("scenarios", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    _ts("retired_at", nullable=True),
    Column("retired_by", Text),
    # The publisher's change note (not checksummed).
    Column("note", Text),
    PrimaryKeyConstraint("tenant_id", "graph_id", "version"),
    CheckConstraint("version > 0", name="version"),
    CheckConstraint(_one_of("kind", GraphKindName), name="kind"),
    CheckConstraint(_one_of("status", GraphStatus), name="status"),
    CheckConstraint(
        "(status = 'RETIRED') = (retired_at IS NOT NULL) "
        "AND (retired_at IS NULL) = (retired_by IS NULL)",
        name="retired",
    ),
)

support_case = Table(
    "support_case",
    metadata,
    Column("case_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("customer_ref", Text),
    Column("status", Text, nullable=False),
    Column("owner", Text, nullable=False),
    Column("priority", SmallInteger, nullable=False),
    Column("version", BigInteger, nullable=False),
    _ts("opened_at"),
    _ts("closed_at", nullable=True),
    # A case is one objective; NULL intent only on rows written before it.
    Column("intent", Text),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    PrimaryKeyConstraint("case_id"),
    CheckConstraint(_one_of("status", CaseStatus), name="status"),
    CheckConstraint(_one_of("owner", CaseOwner), name="owner"),
    CheckConstraint("(status = 'CLOSED') = (closed_at IS NOT NULL)", name="closed"),
    CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
    Index(
        "ix_support_case_customer_open",
        "tenant_id",
        "customer_ref",
        "status",
        postgresql_where=text("customer_ref IS NOT NULL AND status <> 'CLOSED'"),
    ),
)

traversal = Table(
    "traversal",
    metadata,
    Column("traversal_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("case_id", Uuid, nullable=False),
    Column("origin_conversation_id", Uuid),
    Column("graph_id", Text, nullable=False),
    Column("graph_version", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("frame_stack", JSONB, nullable=False),
    Column("outcome", Text),
    Column("version", BigInteger, nullable=False),
    Column("wake_failures", SmallInteger, nullable=False, server_default="0"),
    Column("lease_owner", Text),
    _ts("lease_expires_at", nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
    _ts("completed_at", nullable=True),
    PrimaryKeyConstraint("traversal_id"),
    ForeignKeyConstraint(["case_id"], [support_case.c.case_id], ondelete="RESTRICT"),
    ForeignKeyConstraint(
        ["tenant_id", "graph_id", "graph_version"],
        [graph.c.tenant_id, graph.c.graph_id, graph.c.version],
        ondelete="RESTRICT",
    ),
    CheckConstraint(_one_of("status", TraversalStatus), name="status"),
    CheckConstraint("(lease_owner IS NULL) = (lease_expires_at IS NULL)", name="lease"),
    CheckConstraint(f"({_TERMINAL}) = (completed_at IS NOT NULL)", name="terminal"),
    Index("ix_traversal_case", "case_id", "status"),
    Index(
        "ix_traversal_recovery",
        "lease_expires_at",
        postgresql_where=text("status = 'RUNNING'"),
    ),
    Index(
        "ix_traversal_active_graph",
        "tenant_id",
        "graph_id",
        "graph_version",
        postgresql_where=text(f"NOT ({_TERMINAL})"),
    ),
    # The traversals changed since the last export.
    Index("ix_traversal_updated", "tenant_id", "updated_at", "traversal_id"),
    # One open traversal per root graph per case.
    Index(
        "uq_traversal_open_per_case_graph",
        "case_id",
        "graph_id",
        unique=True,
        postgresql_where=text(f"NOT ({_TERMINAL})"),
    ),
)

node_visit = Table(
    "node_visit",
    metadata,
    Column("traversal_id", Uuid, nullable=False),
    Column("visit_seq", Integer, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("frame_depth", SmallInteger, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("graph_version", Integer, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("node_type", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("edge_label", Text),
    Column("to_node_id", Text),
    Column("result", JSONB, nullable=False),
    _ts("started_at"),
    _ts("ended_at"),
    PrimaryKeyConstraint("traversal_id", "visit_seq"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("status", VisitStatus), name="status"),
    CheckConstraint("visit_seq > 0", name="seq"),
    CheckConstraint("(edge_label IS NULL) = (to_node_id IS NULL)", name="edge"),
    CheckConstraint("ended_at >= started_at", name="time"),
)

traversal_wait = Table(
    "traversal_wait",
    metadata,
    Column("traversal_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("event_source", Text),
    Column("event_key", Text),
    Column("hint_sources", ARRAY(Text), nullable=False),
    _ts("opened_at"),
    _ts("deadline_at", nullable=True),
    PrimaryKeyConstraint("traversal_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("kind", WaitKind), name="kind"),
    CheckConstraint("kind <> 'EVENT' OR event_source IS NOT NULL", name="event"),
)

traversal_signal = Table(
    "traversal_signal",
    metadata,
    Column("signal_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("dedupe_key", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("source", Text),
    Column("correlation_key", Text),
    Column("payload", JSONB, nullable=False),
    _ts("received_at"),
    _ts("consumed_at", nullable=True),
    Column("consumed_visit_seq", Integer),
    PrimaryKeyConstraint("signal_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    UniqueConstraint("traversal_id", "dedupe_key", name="uq_traversal_signal_dedupe"),
    CheckConstraint(_one_of("kind", SignalKind), name="kind"),
    CheckConstraint("(consumed_at IS NULL) = (consumed_visit_seq IS NULL)", name="consumed"),
    Index(
        "ix_traversal_signal_pending",
        "traversal_id",
        "received_at",
        postgresql_where=text("consumed_at IS NULL"),
    ),
)

traversal_timer = Table(
    "traversal_timer",
    metadata,
    Column("timer_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("purpose", Text, nullable=False),
    _ts("due_at"),
    _ts("fired_at", nullable=True),
    _ts("cancelled_at", nullable=True),
    PrimaryKeyConstraint("timer_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("purpose", TimerPurpose), name="purpose"),
    CheckConstraint("fired_at IS NULL OR cancelled_at IS NULL", name="final"),
    Index("ix_traversal_timer_due", "due_at", postgresql_where=text(_LIVE_TIMER)),
    # No duplicate live timers for one node and purpose.
    Index(
        "uq_traversal_timer_active",
        "traversal_id",
        "node_id",
        "purpose",
        unique=True,
        postgresql_where=text(_LIVE_TIMER),
    ),
)

turn_result = Table(
    "turn_result",
    metadata,
    Column("traversal_id", Uuid, nullable=False),
    Column("turn_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("outcome", JSONB, nullable=False),
    _ts("recorded_at"),
    PrimaryKeyConstraint("traversal_id", "turn_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
)

decision = Table(
    "decision",
    metadata,
    Column("decision_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("visit_seq", Integer, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("graph_version", Integer, nullable=False),
    Column("policy_id", Text, nullable=False),
    Column("matched_rule", Text),
    Column("is_unknown", Boolean, nullable=False),
    Column("inputs", JSONB, nullable=False),
    Column("outcome", JSONB, nullable=False),
    Column("reason_codes", ARRAY(Text), nullable=False),
    _ts("decided_at"),
    PrimaryKeyConstraint("decision_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint("is_unknown = (matched_rule IS NULL)", name="unknown"),
    Index("ix_decision_traversal", "traversal_id", "visit_seq"),
)


# --- integrations, identity, generic counters -----------------

tool_call = Table(
    "tool_call",
    metadata,
    Column("tool_call_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("visit_seq", Integer, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("operation", Text, nullable=False),
    Column("op_class", Text, nullable=False),
    Column("idempotency_key", Text),
    Column("status", Text, nullable=False),
    Column("error_category", Text),
    Column("business_reason", Text),
    Column("downstream_ref", Text),
    Column("request", JSONB, nullable=False),
    Column("response", JSONB),
    Column("result", JSONB),
    Column("attempts", SmallInteger, nullable=False),
    Column("latency_ms", Integer),
    _ts("started_at"),
    _ts("completed_at", nullable=True),
    _ts("reconciled_at", nullable=True),
    PrimaryKeyConstraint("tool_call_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("op_class", [c.value for c in ToolOpClass]), name="class"),
    CheckConstraint(_one_of("status", [s.value for s in ToolCallStatus]), name="status"),
    CheckConstraint("(op_class = 'READ') = (idempotency_key IS NULL)", name="key"),
    CheckConstraint("(status = 'PENDING') = (completed_at IS NULL)", name="done"),
    CheckConstraint("status <> 'FAILED' OR error_category IS NOT NULL", name="error"),
    Index(
        "uq_tool_call_idempotency",
        "tenant_id",
        "idempotency_key",
        unique=True,
        postgresql_where=text("idempotency_key IS NOT NULL"),
    ),
    Index("ix_tool_call_traversal", "traversal_id", "visit_seq"),
    Index(
        "ix_tool_call_unresolved",
        "tenant_id",
        "started_at",
        postgresql_where=text("status IN ('PENDING', 'UNKNOWN')"),
    ),
)

correlation = Table(
    "correlation",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("correlation_key", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("node_id", Text, nullable=False),
    _ts("registered_at"),
    _ts("expires_at"),
    PrimaryKeyConstraint("tenant_id", "source", "correlation_key"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    Index("ix_correlation_traversal", "traversal_id"),
    Index("ix_correlation_expiry", "expires_at"),
)

contact = Table(
    "contact",
    metadata,
    Column("contact_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("channel", Text, nullable=False),
    Column("channel_user_key", Text, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("contact_id"),
    UniqueConstraint("tenant_id", "channel", "channel_user_key", name="uq_contact_channel_user"),
    CheckConstraint(_one_of("channel", [c.value for c in ContactChannel]), name="channel"),
)

contact_customer = Table(
    "contact_customer",
    metadata,
    Column("contact_id", Uuid, nullable=False),
    Column("customer_ref", Text, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("source", Text, nullable=False),
    _ts("linked_at"),
    _ts("last_used_at"),
    PrimaryKeyConstraint("contact_id", "customer_ref"),
    ForeignKeyConstraint(["contact_id"], [contact.c.contact_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("source", [s.value for s in LinkSource]), name="source"),
    Index("ix_contact_customer_ref", "tenant_id", "customer_ref"),
)

counter = Table(
    "counter",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("namespace", Text, nullable=False),
    Column("subject_key", Text, nullable=False),
    Column("count", Integer, nullable=False),
    _ts("window_started_at"),
    _ts("last_event_at"),
    Column("last_event_ref", Text, nullable=False),
    Column("version", BigInteger, nullable=False),
    _ts("updated_at"),
    PrimaryKeyConstraint("tenant_id", "namespace", "subject_key"),
    CheckConstraint("count >= 0", name="count"),
)

counter_event = Table(
    "counter_event",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("namespace", Text, nullable=False),
    Column("subject_key", Text, nullable=False),
    Column("event_ref", Text, nullable=False),
    _ts("counted_at"),
    PrimaryKeyConstraint("tenant_id", "namespace", "subject_key", "event_ref"),
    ForeignKeyConstraint(
        ["tenant_id", "namespace", "subject_key"],
        [counter.c.tenant_id, counter.c.namespace, counter.c.subject_key],
        ondelete="RESTRICT",
    ),
)


# --- model audit ------------------------------------------------
# `conversation_id` gets its foreign key in 0009_dialogue, when `conversation` exists.

model_call = Table(
    "model_call",
    metadata,
    Column("model_call_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("traversal_id", Uuid),
    Column("visit_seq", Integer),
    Column("conversation_id", Uuid),
    Column("turn_id", Uuid),
    Column("purpose", Text, nullable=False),
    Column("tier", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("prompt_ref", Text, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cache_read_tokens", Integer, nullable=False),
    Column("cache_write_tokens", Integer, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("stop_reason", Text, nullable=False),
    Column("request", JSONB, nullable=False),
    Column("response", JSONB, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("model_call_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("purpose", [p.value for p in ModelPurpose]), name="purpose"),
    CheckConstraint("traversal_id IS NOT NULL OR conversation_id IS NOT NULL", name="owner"),
    CheckConstraint(
        "input_tokens >= 0 AND output_tokens >= 0 AND cache_read_tokens >= 0 "
        "AND cache_write_tokens >= 0",
        name="tokens",
    ),
    Index(
        "ix_model_call_traversal",
        "traversal_id",
        "visit_seq",
        postgresql_where=text("traversal_id IS NOT NULL"),
    ),
    Index(
        "ix_model_call_conversation",
        "conversation_id",
        "created_at",
        postgresql_where=text("conversation_id IS NOT NULL"),
    ),
)


# --- dialogue ------------------------------------------------

conversation = Table(
    "conversation",
    metadata,
    Column("conversation_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("contact_id", Uuid, nullable=False),
    Column("channel", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("owner", Text, nullable=False),
    Column("language", Text),
    _ts("started_at"),
    _ts("last_turn_at"),
    _ts("closed_at", nullable=True),
    Column("channel_session_id", Uuid),
    _ts("channel_session_received_at", nullable=True),
    PrimaryKeyConstraint("conversation_id"),
    ForeignKeyConstraint(["contact_id"], [contact.c.contact_id], ondelete="RESTRICT"),
    CheckConstraint(_one_of("status", [s.value for s in ConversationStatus]), name="status"),
    CheckConstraint(_one_of("owner", [o.value for o in ConversationOwner]), name="owner"),
    CheckConstraint("(status = 'CLOSED') = (closed_at IS NOT NULL)", name="closed"),
    UniqueConstraint("tenant_id", "channel_session_id"),
    Index(
        "uq_conversation_open_per_contact",
        "contact_id",
        unique=True,
        postgresql_where=text("status = 'OPEN'"),
    ),
    # The chat history lists the latest activity first.
    Index("ix_conversation_recent", "tenant_id", "last_turn_at", "conversation_id"),
)

# A name and a view-only link for a stored conversation.
saved_chat = Table(
    "saved_chat",
    metadata,
    Column("saved_chat_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("name", Text, nullable=False),
    Column("share_token", Text, nullable=False),
    _ts("through_at"),
    Column("through_turn_id", Uuid, nullable=False),
    Column("messages", Integer, nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
    PrimaryKeyConstraint("saved_chat_id"),
    ForeignKeyConstraint(["conversation_id"], [conversation.c.conversation_id], ondelete="CASCADE"),
    UniqueConstraint("tenant_id", "conversation_id", name="uq_saved_chat_conversation"),
    UniqueConstraint("share_token", name="uq_saved_chat_share_token"),
    Index("ix_saved_chat_updated", "tenant_id", "updated_at"),
)

conversation_state = Table(
    "conversation_state",
    metadata,
    Column("conversation_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("version", BigInteger, nullable=False),
    Column("lease_owner", Text),
    _ts("lease_expires_at", nullable=True),
    Column("state", JSONB, nullable=False),
    _ts("updated_at"),
    PrimaryKeyConstraint("conversation_id"),
    ForeignKeyConstraint(
        ["conversation_id"], [conversation.c.conversation_id], ondelete="RESTRICT"
    ),
    CheckConstraint("(lease_owner IS NULL) = (lease_expires_at IS NULL)", name="lease"),
)

prefetch_snapshot = Table(
    "prefetch_snapshot",
    metadata,
    Column("conversation_id", Uuid, nullable=False),
    _ts("fetched_at", nullable=True),
    _ts("expires_at", nullable=True),
    Column("sections", JSONB, nullable=False),
    Column("invalidated", ARRAY(Text), nullable=False),
    PrimaryKeyConstraint("conversation_id"),
    ForeignKeyConstraint(["conversation_id"], [conversation.c.conversation_id], ondelete="CASCADE"),
)

CLEANED_TURN = "direction = 'OUT' AND (content -> 'hidden') IS NOT NULL"
"""The rows of `ix_turn_cleaned`; the query must say the same for Postgres to use it."""

turn = Table(
    "turn",
    metadata,
    Column("turn_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("channel", Text, nullable=False),
    Column("direction", Text, nullable=False),
    Column("channel_msg_id", Text),
    Column("content", JSONB, nullable=False),
    # none_as_null: an unset binding record is SQL NULL (ck_turn_outbound_fields), not JSON null.
    Column("understanding", JSONB(none_as_null=True)),
    _ts("created_at"),
    _ts("processed_at", nullable=True),
    PrimaryKeyConstraint("turn_id"),
    ForeignKeyConstraint(
        ["conversation_id"], [conversation.c.conversation_id], ondelete="RESTRICT"
    ),
    CheckConstraint(_one_of("direction", [d.value for d in TurnDirection]), name="direction"),
    CheckConstraint("direction = 'OUT' OR channel_msg_id IS NOT NULL", name="inbound_fields"),
    CheckConstraint(
        "direction = 'IN' OR (understanding IS NULL AND processed_at IS NULL)",
        name="outbound_fields",
    ),
    Index(
        "uq_turn_inbound_msg",
        "tenant_id",
        "channel",
        "channel_msg_id",
        unique=True,
        postgresql_where=text("direction = 'IN'"),
    ),
    Index("ix_turn_conversation_time", "conversation_id", text("created_at DESC")),
    Index(
        "ix_turn_pending",
        "conversation_id",
        "created_at",
        postgresql_where=text("direction = 'IN' AND processed_at IS NULL"),
    ),
    # The scheduled export reads turns in the order they were processed.
    Index(
        "ix_turn_processed",
        "tenant_id",
        "processed_at",
        "turn_id",
        postgresql_where=text("processed_at IS NOT NULL"),
    ),
    # The few replies that had something hidden.
    Index(
        "ix_turn_cleaned",
        "tenant_id",
        "created_at",
        "turn_id",
        postgresql_where=text(CLEANED_TURN),
    ),
)

case_conversation = Table(
    "case_conversation",
    metadata,
    Column("case_id", Uuid, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    _ts("linked_at"),
    PrimaryKeyConstraint("case_id", "conversation_id"),
    ForeignKeyConstraint(["case_id"], [support_case.c.case_id], ondelete="RESTRICT"),
    ForeignKeyConstraint(
        ["conversation_id"], [conversation.c.conversation_id], ondelete="RESTRICT"
    ),
    Index("ix_case_conversation_conversation", "conversation_id"),
)

outbox = Table(
    "outbox",
    metadata,
    Column("outbox_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("conversation_id", Uuid, nullable=False),
    Column("turn_id", Uuid, nullable=False),
    Column("channel", Text, nullable=False),
    Column("dedupe_key", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("attempts", SmallInteger, nullable=False),
    _ts("next_attempt_at"),
    Column("provider_msg_id", Text),
    Column("last_error", Text),
    _ts("created_at"),
    _ts("delivered_at", nullable=True),
    PrimaryKeyConstraint("outbox_id"),
    ForeignKeyConstraint(
        ["conversation_id"], [conversation.c.conversation_id], ondelete="RESTRICT"
    ),
    ForeignKeyConstraint(["turn_id"], [turn.c.turn_id], ondelete="RESTRICT"),
    UniqueConstraint("tenant_id", "dedupe_key", name="uq_outbox_dedupe"),
    CheckConstraint(_one_of("status", [s.value for s in OutboxStatus]), name="status"),
    CheckConstraint("(status = 'DELIVERED') = (delivered_at IS NOT NULL)", name="delivered"),
    Index(
        "ix_outbox_claim",
        "next_attempt_at",
        postgresql_where=text("status IN ('PENDING', 'FAILED')"),
    ),
)

voice_terminal_reply = Table(
    "voice_terminal_reply",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("call_id", Text, nullable=False),
    Column("message_id", Uuid, nullable=False),
    PrimaryKeyConstraint("tenant_id", "call_id"),
)

# --- Traversal notices: endings and handoffs a connector is told about ---------

traversal_notice = Table(
    "traversal_notice",
    metadata,
    Column("notice_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("dedupe_key", Text, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("graph_version", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("end_status", Text),
    Column("outcome", Text),
    Column("chat_status", Text),
    Column("reason", Text),
    Column("conversation_id", Uuid),
    Column("channel", Text),
    Column("turn_session_id", Text),
    Column("status", Text, nullable=False),
    Column("attempts", SmallInteger, nullable=False),
    _ts("next_attempt_at"),
    Column("last_error", Text),
    _ts("created_at"),
    _ts("sent_at", nullable=True),
    PrimaryKeyConstraint("notice_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    UniqueConstraint("tenant_id", "dedupe_key", name="uq_traversal_notice_dedupe"),
    CheckConstraint(_one_of("kind", [k.value for k in NoticeKind]), name="kind"),
    CheckConstraint(_one_of("status", [s.value for s in NoticeStatus]), name="status"),
    CheckConstraint(
        "(kind = 'ENDED') = (end_status IS NOT NULL)"
        f" AND (end_status IS NULL OR {_one_of('end_status', END_STATUSES)})",
        name="end_status",
    ),
    CheckConstraint("(status = 'SENT') = (sent_at IS NOT NULL)", name="sent"),
    Index(
        "ix_traversal_notice_claim",
        "next_attempt_at",
        postgresql_where=text("status IN ('PENDING', 'FAILED')"),
    ),
    Index("ix_traversal_notice_traversal", "traversal_id"),
)

# --- Traversal export: how far each tenant's export has come --------------------

traversal_export = Table(
    "traversal_export",
    metadata,
    Column("tenant_id", Text, nullable=False),
    _ts("next_run_at"),
    _ts("sent_until", nullable=True),
    Column("sent_id", Uuid),
    _ts("turns_sent_until", nullable=True),
    Column("turns_sent_id", Uuid),
    PrimaryKeyConstraint("tenant_id"),
    CheckConstraint("(sent_until IS NULL) = (sent_id IS NULL)", name="sent"),
    CheckConstraint("(turns_sent_until IS NULL) = (turns_sent_id IS NULL)", name="turns_sent"),
)

# Foreign keys from earlier tables to the dialogue tables (added by 0009_dialogue).
traversal.append_constraint(
    ForeignKeyConstraint(
        ["origin_conversation_id"],
        [conversation.c.conversation_id],
        name="fk_traversal_origin_conversation",
        ondelete="RESTRICT",
    )
)
# No FK turn_result.turn_id -> turn: the runtime is usable without the conversation layer
# (runtime tests, triggers deliver turns that have no dialogue row).
model_call.append_constraint(
    ForeignKeyConstraint(
        ["conversation_id"],
        [conversation.c.conversation_id],
        name="fk_model_call_conversation",
        ondelete="RESTRICT",
    )
)


# --- events and humans -----------------------------------------

event_inbox = Table(
    "event_inbox",
    metadata,
    Column("inbox_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("event_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("correlation_key", Text),
    Column("status", Text, nullable=False),
    Column("traversal_id", Uuid),
    Column("payload", JSONB, nullable=False),
    _ts("received_at"),
    _ts("matched_at", nullable=True),
    _ts("expires_at"),
    PrimaryKeyConstraint("inbox_id"),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    UniqueConstraint("tenant_id", "source", "event_id", name="uq_event_inbox_event"),
    CheckConstraint(_one_of("kind", [k.value for k in EventKind]), name="kind"),
    CheckConstraint(_one_of("status", [s.value for s in InboxStatus]), name="status"),
    CheckConstraint(
        "(status = 'MATCHED') = (traversal_id IS NOT NULL AND matched_at IS NOT NULL)",
        name="matched",
    ),
    Index(
        "ix_event_inbox_unmatched",
        "tenant_id",
        "source",
        "correlation_key",
        postgresql_where=text("status = 'UNMATCHED'"),
    ),
    Index("ix_event_inbox_expiry", "expires_at", postgresql_where=text("status = 'UNMATCHED'")),
)

human_task = Table(
    "human_task",
    metadata,
    Column("task_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("case_id", Uuid, nullable=False),
    Column("traversal_id", Uuid, nullable=False),
    Column("conversation_id", Uuid),
    Column("queue", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("assignee", Text),
    Column("reason_codes", ARRAY(Text), nullable=False),
    Column("package", JSONB, nullable=False),
    Column("outcome", JSONB),
    _ts("sla_due_at"),
    Column("version", BigInteger, nullable=False),
    _ts("created_at"),
    _ts("claimed_at", nullable=True),
    _ts("released_at", nullable=True),
    PrimaryKeyConstraint("task_id"),
    ForeignKeyConstraint(
        ["case_id"], [support_case.c.case_id], name="fk_human_task_case", ondelete="RESTRICT"
    ),
    ForeignKeyConstraint(["traversal_id"], [traversal.c.traversal_id], ondelete="RESTRICT"),
    ForeignKeyConstraint(
        ["conversation_id"], [conversation.c.conversation_id], ondelete="RESTRICT"
    ),
    CheckConstraint(_one_of("status", [s.value for s in HumanTaskStatus]), name="status"),
    CheckConstraint(
        "status <> 'CLAIMED' OR (assignee IS NOT NULL AND claimed_at IS NOT NULL)",
        name="claimed",
    ),
    CheckConstraint(
        "(status = 'RELEASED') = (released_at IS NOT NULL AND outcome IS NOT NULL)",
        name="released",
    ),
    Index(
        "uq_human_task_active_per_traversal",
        "traversal_id",
        unique=True,
        postgresql_where=text("status IN ('OPEN', 'CLAIMED')"),
    ),
    Index(
        "ix_human_task_queue",
        "tenant_id",
        "queue",
        "sla_due_at",
        postgresql_where=text("status IN ('OPEN', 'CLAIMED')"),
    ),
)

human_task_note = Table(
    "human_task_note",
    metadata,
    Column("note_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("task_id", Uuid, nullable=False),
    Column("author", Text, nullable=False),
    Column("body", Text, nullable=False),
    _ts("created_at"),
    PrimaryKeyConstraint("note_id"),
    ForeignKeyConstraint(
        ["task_id"], [human_task.c.task_id], name="fk_human_task_note_task", ondelete="RESTRICT"
    ),
    Index("ix_human_task_note_task", "task_id", "created_at"),
)


# --- graph builder ----------------------------------

_GRAPH_KEY = ["tenant_id", "graph_id"]
_FINAL_CHECK = _one_of("status", sorted(FINAL_CHECK_STATUSES))

graph_draft = Table(
    "graph_draft",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("base_version", Integer),
    Column("revision", Integer, nullable=False),
    Column("spec", JSONB, nullable=False),
    Column("layout", JSONB),
    Column("scenarios", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    _ts("created_at"),
    Column("created_by", Text, nullable=False),
    _ts("updated_at"),
    Column("updated_by", Text, nullable=False),
    PrimaryKeyConstraint(*_GRAPH_KEY),
    CheckConstraint(_one_of("kind", GraphKindName), name="kind"),
    CheckConstraint("revision > 0", name="revision"),
)

graph_active = Table(
    "graph_active",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("version", Integer, nullable=False),
    _ts("activated_at"),
    Column("activated_by", Text, nullable=False),
    PrimaryKeyConstraint(*_GRAPH_KEY),
    ForeignKeyConstraint(
        ["tenant_id", "graph_id", "version"],
        [graph.c.tenant_id, graph.c.graph_id, graph.c.version],
        ondelete="RESTRICT",
    ),
)

graph_check_run = Table(
    "graph_check_run",
    metadata,
    Column("check_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("draft_revision", Integer),
    Column("candidate_checksum", Text, nullable=False),
    Column("status", Text, nullable=False),
    _ts("requested_at"),
    Column("requested_by", Text, nullable=False),
    Column("lease_owner", Text),
    _ts("lease_expires_at", nullable=True),
    _ts("started_at", nullable=True),
    _ts("finished_at", nullable=True),
    Column("report", JSONB),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("kind", Text, nullable=False, server_default=text("'GATE'")),
    Column("suggestion_ids", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("scenario_ids", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    # A run checks a draft revision or a published version, never both.
    Column("graph_version", Integer),
    PrimaryKeyConstraint("check_id"),
    CheckConstraint("(draft_revision IS NULL) <> (graph_version IS NULL)", name="one_target"),
    CheckConstraint(_one_of("status", CheckRunStatus), name="status"),
    CheckConstraint("(lease_owner IS NULL) = (lease_expires_at IS NULL)", name="lease"),
    CheckConstraint("status <> 'RUNNING' OR lease_owner IS NOT NULL", name="running"),
    CheckConstraint(f"({_FINAL_CHECK}) = (finished_at IS NOT NULL)", name="finished"),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint("kind IN ('GATE', 'EXPLORE')", name="kind"),
    # claim_next: PENDING runs and RUNNING runs whose worker may have died, oldest first.
    Index(
        "ix_graph_check_run_claimable",
        "requested_at",
        postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
    ),
    # latest_for: the newest run of one candidate (a backward index scan).
    Index(
        "ix_graph_check_run_latest",
        "tenant_id",
        "graph_id",
        "candidate_checksum",
        "draft_revision",
        "requested_at",
    ),
)

graph_test_suggestion = Table(
    "graph_test_suggestion",
    metadata,
    Column("id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("draft_revision", Integer, nullable=False),
    Column("spec_checksum", Text, nullable=False),
    Column("path_id", Text, nullable=False),
    Column("criterion", Text, nullable=False),
    Column("scenario", JSONB, nullable=False),
    Column("fixture_ref", Text),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("needs_model", Boolean, nullable=False),
    Column("diagnosis", JSONB),
    PrimaryKeyConstraint("tenant_id", "id"),
    UniqueConstraint(
        "tenant_id",
        "graph_id",
        "spec_checksum",
        "criterion",
        "path_id",
        name="uq_graph_test_suggestion_route",
    ),
    CheckConstraint(_one_of("status", SuggestionStatus), name="status"),
    CheckConstraint(_one_of("criterion", CoverageCriterion), name="criterion"),
    Index("ix_graph_test_suggestion_draft", "tenant_id", "graph_id", "spec_checksum", "id"),
)

test_fixture = Table(
    "test_fixture",
    metadata,
    Column("id", Text, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("base", Text),
    Column("data", JSONB, nullable=False),
    Column("covers", JSONB, nullable=False),
    Column("origin", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("revision", Integer, nullable=False, server_default=text("1")),
    PrimaryKeyConstraint("tenant_id", "id"),
    CheckConstraint(_one_of("origin", FixtureOrigin), name="origin"),
    CheckConstraint("revision >= 1", name="revision"),
)

# Saved test chat transcripts.
test_chat_transcript = Table(
    "test_chat_transcript",
    metadata,
    Column("tenant_id", Text, nullable=False),
    Column("preview_id", Uuid, nullable=False),
    Column("mode", Text, nullable=False),
    Column("target_kind", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("target_ref", Text, nullable=False),
    Column("active", JSONB, nullable=False),
    Column("channel", Text, nullable=False),
    Column("fixture", Text),
    Column("created_by", Text, nullable=False),
    _ts("started_at"),
    _ts("ended_at"),
    Column("end_reason", Text, nullable=False),
    Column("turns", Integer, nullable=False),
    Column("entries", JSONB, nullable=False),
    PrimaryKeyConstraint("tenant_id", "preview_id"),
    CheckConstraint(_one_of("mode", TestChatMode), name="mode"),
    CheckConstraint(_one_of("target_kind", TargetKind), name="target_kind"),
    CheckConstraint(_one_of("end_reason", TranscriptEnd), name="end_reason"),
    CheckConstraint("turns >= 0", name="turns"),
    Index("ix_test_chat_transcript_ended", "tenant_id", "ended_at"),
)

graph_event = Table(
    "graph_event",
    metadata,
    Column("event_id", Uuid, nullable=False),
    Column("tenant_id", Text, nullable=False),
    Column("graph_id", Text, nullable=False),
    Column("version", Integer),
    Column("kind", Text, nullable=False),
    Column("actor", Text, nullable=False),
    _ts("at"),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    PrimaryKeyConstraint("event_id"),
    CheckConstraint(_one_of("kind", GraphEventKind), name="kind"),
    Index("ix_graph_event_graph", "tenant_id", "graph_id", "at"),
)
