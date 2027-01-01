"""The dialogue side of the engine: conversations, their hot state, and turns.

A conversation belongs to one contact on one channel; its versioned state (the objective agenda,
the conversation's own pending question, the confirmed account, counters) is rewritten every
turn under the conversation lease. Turns are the durable record of what was
said, inbound and outbound; an inbound turn with `processed_at` unset is queued behind the
lease.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, NewType
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from engine.domain.contact import ContactChannel, contact_channel_of
from engine.domain.customer_context import CustomerContext, CustomerRef
from engine.domain.language import ReplyLanguage
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue

ConversationId = NewType("ConversationId", UUID)

MAX_PAUSED_OBJECTIVES = 3
"""At most three paused objectives."""
MAX_QUEUED_OBJECTIVES = 5
"""Objectives queued for after the active one; later requests beyond it are not queued."""
MAX_PERSON_REQUESTED = 5
"""Task ids kept in `ConversationState.person_requested`."""
MAX_HELD_LINES = 5
"""Lines kept in `ConversationState.held`; older ones drop off."""
LEGACY_STATE_KEYS = frozenset(
    {
        "focus_stack",
        "deferred_intents",
        "offer",
        "continuity_checked",
        "case_id",
        "confirmed_customer_ref",
        "customer_refs",
    }
)
"""Keys of states saved by earlier versions of the conversation layer; dropped when a state is
read."""


class ConversationStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ConversationOwner(StrEnum):
    """Who answers the customer: the automation (graphs) or a human agent."""

    AUTOMATION = "AUTOMATION"
    AGENT = "AGENT"


@dataclass(frozen=True, slots=True, kw_only=True)
class Conversation:
    conversation_id: ConversationId
    tenant_id: str
    contact_id: UUID
    channel: str
    status: ConversationStatus
    owner: ConversationOwner
    started_at: datetime
    last_turn_at: datetime
    language: str | None = None
    closed_at: datetime | None = None
    channel_session_id: UUID | None = None
    channel_session_received_at: datetime | None = None


class _State(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ContactInfo(_State):
    """The contact the conversation is with; graphs read it as `conversation.contact`."""

    id: UUID
    channel: str
    """The channel adapter the conversation runs on (`cli`, `web`, `whatsapp`, `webchat`)."""
    contact_channel: ContactChannel | None = None
    """The kind of channel the contact is on (`WEB`, `WHATSAPP`, ...), which graphs'
    `requires.channels` name. None in states saved before it was recorded."""
    user_key: str
    """The channel's user key (a phone number for messaging and the CLI); PII."""
    phone: str | None = None
    """The customer's mobile number (E.164 digits) once known on a channel whose user key is
    not a number (web chat). `conversation.contact.mobile` resolves to it; PII. A workflow may
    have recorded what the customer typed, so it says nothing about who they are."""
    verified_phone: str | None = None
    """The number the channel itself vouched for in a message's envelope; PII."""

    @property
    def verified_address(self) -> str:
        """The address the channel says the customer writes from: the only thing about them a
        connector may decide access by. Never something the customer said."""
        return self.verified_phone or self.user_key

    def routing_channel(self) -> ContactChannel | None:
        """The contact channel routing checks eligibility against: the recorded one, else
        the one the adapter is named after (states saved before it was recorded)."""
        return self.contact_channel or contact_channel_of(self.channel)


class ObjectiveAgenda(_State):
    """The conversation's objectives, as case ids only: status, details and
    runs are read from their own rows, never copied here."""

    active: UUID | None = None
    """The front objective: the one whose question the customer sees."""
    background: UUID | None = None
    """The one objective whose run walks beside the front one until it needs
    the customer; its question is held (never shown) until it comes to the front."""
    paused: tuple[UUID, ...] = ()
    """Oldest pause first; each has a live run that stays waiting and silent."""
    queued: tuple[UUID, ...] = ()
    """In the order the customer stated them; no run yet."""

    @property
    def is_empty(self) -> bool:
        return (
            self.active is None and self.background is None and not self.paused and not self.queued
        )


class AskingKind(StrEnum):
    """Why the conversation itself asks a yes/no question (a repeat of an open request, or "next
    up")."""

    REPEAT_OPEN = "REPEAT_OPEN"
    """The request matches an objective that is still open: continue it?"""
    NEXT_UP = "NEXT_UP"
    """The active objective ended: go on with the paused or queued one?"""


class ConversationQuestion(_State):
    """A yes/no question the conversation asked (not a workflow's), kept for one reply."""

    kind: AskingKind
    objective: UUID
    intent: str | None = None
    title: str
    """The request's name for the models that read the reply (never shown to the customer)."""
    text: str | None = None
    """The question as worded for the customer when it was asked,
    so a re-ask shows the same words; None: the configured line."""
    run: UUID | None = None
    """The objective's live run when asked (continue it on "yes"); None = start one."""
    now: bool = False
    """The request was for "now" (the reading, never a button, decides switching)."""
    asked_at: datetime
    times_asked: int = 1
    """How many times in a row this question (about this objective) has been shown: the
    rules ask it a third time only with its buttons and a way out."""


class HeldLine(_State):
    """A line about the background request kept until the front request ends,
    so it is never said mid front flow: the conversation's own (its failure), or a message its
    run said on a timer wake while the front request ran (a timeout or an expiry). Its
    `delivery_key` (the turn's that held it, or the run message's own) makes it go out once."""

    objective: UUID
    intent: str | None = None
    kind: str | None = None
    """The conversation line's kind (`LineKind` value), so it is worded about its request when
    said; None: the run's own message, said word for word (its facts come from the graph's
    templates, never re-worded)."""
    text: str
    """The configured text (the fallback when no model words it), or the run's message."""
    delivery_key: str
    response_id: str | None = None


class ConfirmedCustomer(_State):
    """The account the customer confirmed in this conversation, and when."""

    ref: CustomerRef
    confirmed_at: datetime


class ConversationState(_State):
    """`conversation_state.state`: everything the manager needs between turns.

    States saved by earlier versions carry the focus stack, deferred intents, the continuity
    offer and the untimed confirmation; they are read without them (no migration), and a
    legacy shared `case_id` becomes the active objective of an empty agenda."""

    contact: ContactInfo
    language: str = "en"
    reply_language: ReplyLanguage | None = None
    """The reply language the customer asked for by name: it holds, whatever
    language they write in, until they ask for another one. None: they never asked, and the
    replies follow the language they write in."""
    customer_context: CustomerContext | None = None
    confirmed_customer: ConfirmedCustomer | None = None
    """The account the customer selected in this conversation (not a stored contact link),
    with its time; cleared at turn load once lapsed."""
    objectives: ObjectiveAgenda = ObjectiveAgenda()
    asking: ConversationQuestion | None = None
    """The conversation's own yes/no question awaiting the next reply."""
    held: tuple[HeldLine, ...] = ()
    """Lines about a background request said when the front one ends; oldest
    first, at most `MAX_HELD_LINES`."""
    handoff_traversal_id: UUID | None = None
    """The traversal whose `HANDOFF` gave the conversation to an agent."""
    person_requested: tuple[UUID, ...] = ()
    """Human tasks created because the customer asked for a person in this conversation (the
    engine's own request path): a person owns the chat from the start, not only once
    someone picks the task up. Newest last, at most `MAX_PERSON_REQUESTED`; ids of tasks no
    longer active are dropped when the turn is saved."""
    unclear_turns: int = Field(default=0, ge=0)
    menu_turns: int = Field(default=0, ge=0)
    """Replies in a row that showed the catalog menu (not counting `help`): the rules lead
    the next one with another line."""
    unfit_answers: int = Field(default=0, ge=0)
    """Replies in a row that asked a workflow's question again because nothing in the message
    could fit its slot's pattern (`answer.unfit`): at the limit the message is delivered."""
    signal_turns: dict[str, int] = Field(default_factory=dict)
    """How many messages of this conversation showed each mood signal (names only);
    kept with the conversation, never with the contact."""
    last_turn_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_keys(cls, data: Any) -> Any:
        if not isinstance(data, Mapping) or not LEGACY_STATE_KEYS & data.keys():
            return data
        kept = {k: v for k, v in data.items() if k not in LEGACY_STATE_KEYS}
        case_id = data.get("case_id")
        if case_id is not None and not kept.get("objectives"):
            kept["objectives"] = {"active": case_id}
        return kept

    @property
    def confirmed_ref(self) -> CustomerRef | None:
        return self.confirmed_customer.ref if self.confirmed_customer is not None else None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationStateRecord:
    """A `conversation_state` row: the state plus its version and lease (CAS)."""

    conversation_id: ConversationId
    tenant_id: str
    version: int
    state: ConversationState
    updated_at: datetime
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None


class TurnDirection(StrEnum):
    IN = "IN"
    OUT = "OUT"


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnRecord:
    """A `turn` row. `content` holds what was said (inbound: text, button, attachment
    metadata; outbound: the rendered message); `understanding` holds, for inbound turns, the
    binding record and the ids of the replies (so a duplicate gets the same replies)."""

    turn_id: TurnId
    tenant_id: str
    conversation_id: ConversationId
    channel: str
    direction: TurnDirection
    content: Mapping[str, JsonValue]
    created_at: datetime
    channel_msg_id: str | None = None
    understanding: Mapping[str, JsonValue] | None = None
    processed_at: datetime | None = None


class OutboxStatus(StrEnum):
    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    DEAD = "DEAD"


@dataclass(frozen=True, slots=True, kw_only=True)
class OutboxMessage:
    """An `outbox` row: one outbound turn waiting for (or done with) channel delivery."""

    outbox_id: UUID
    tenant_id: str
    conversation_id: ConversationId
    turn_id: TurnId
    channel: str
    dedupe_key: str
    payload: Mapping[str, JsonValue]
    status: OutboxStatus
    attempts: int
    next_attempt_at: datetime
    created_at: datetime
    provider_msg_id: str | None = None
    last_error: str | None = None
    delivered_at: datetime | None = None
