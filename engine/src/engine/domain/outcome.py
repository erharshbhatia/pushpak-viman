"""`TraversalOutcome`: what a wake of a traversal tells the conversation layer.

`deliver_turn` returns one; background wakes (signals, timers, recovery) hand one to the
`OutcomeListener`. Every outcome carries the customer-facing `messages` the wake produced
(`INFORM`, `RESPOND`, and the question itself for `NeedInput`); together these messages are the
response. Outcomes are Pydantic models because they are stored whole (`turn_result.outcome`).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter

from engine.domain.turn import TurnId
from engine.domain.wait import WaitKind


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EvidenceItem(_Model):
    """One evidence value of an `LLM_PHRASED` response, read when the response was rendered."""

    path: str
    """The response's evidence path (`ctx.<slot>...`)."""
    value: JsonValue
    """The value, tagged-JSON encoded (`engine.domain.values.encode_value`)."""
    source: str | None = None
    """The slot's `FactSource`."""
    tool_call_id: UUID | None = None
    observed_at: datetime | None = None


class PhrasingInput(_Model):
    """What the composer needs to phrase an `LLM_PHRASED` response after the wake: its
    instructions and its evidence, captured at render time because the frame that rendered
    it may have been popped by the time the conversation layer composes."""

    graph: str
    instructions: str
    evidence: tuple[EvidenceItem, ...] = ()


class StoredAttachment(_Model):
    """A stored file reference that can be delivered without a download URL."""

    model_config = ConfigDict(validate_by_name=True)

    media_id: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,128}$",
        validation_alias=AliasChoices("media_id", "mediaId"),
        serialization_alias="mediaId",
    )
    file_name: str = Field(
        min_length=1,
        max_length=255,
        validation_alias=AliasChoices("file_name", "fileName"),
        serialization_alias="fileName",
    )
    mime_type: str | None = Field(
        default=None,
        validation_alias=AliasChoices("mime_type", "mimeType"),
        serialization_alias="mimeType",
        exclude_if=lambda value: value is None,
    )


class RenderedMessage(_Model):
    """One customer-facing message: the response id and its rendered text.

    The engine renders `TEMPLATE` responses and the fallback of `LLM_PHRASED` ones; for the latter
    `phrasing` carries the instructions and evidence the response composer phrases from,
    and the rendered fallback is sent whenever phrasing fails validation.
    """

    response_id: str
    text: str
    mode: Literal["TEMPLATE", "LLM_PHRASED"] = "TEMPLATE"
    phrasing: PhrasingInput | None = None
    attachments: tuple[StoredAttachment, ...] = Field(default=(), exclude_if=lambda refs: not refs)
    voice_transfer_to: str | None = Field(default=None, exclude_if=lambda value: value is None)
    voice_transfer_turn_id: TurnId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    delivery_key: str | None = None
    """Set by the runtime when it commits the visit that produced the message:
    `traversal_id:visit_seq:index`. The outbox row of the message carries it as its dedupe key,
    so however many times the message reaches the conversation layer it is sent once."""


class ChoiceOption(_Model):
    id: str
    label: str
    description: str | None = None
    """A second line under the label (a WhatsApp list row's description); None for none."""


class SlotSchema(_Model):
    name: str
    type: str
    pattern: str | None = None


class NeedInput(_Model):
    """A dialogue node asked a question and waits for the answer."""

    kind: Literal["NEED_INPUT"] = "NEED_INPUT"
    node_id: str
    node_type: str
    prompt: RenderedMessage
    slot: SlotSchema | None = None
    options: tuple[ChoiceOption, ...] = ()
    attempt: int = 1
    expires_at: datetime | None = None
    messages: tuple[RenderedMessage, ...] = ()


class Waiting(_Model):
    """The traversal waits for an event, a timer, or a human (the wait stays open)."""

    kind: Literal["WAITING"] = "WAITING"
    node_id: str
    wait_kind: WaitKind
    reason: str
    """Customer-safe description of what is awaited (the wait node's description, or its
    source), for a generic truthful status when the node has no `turn` edge."""
    expected_by: datetime | None = None
    messages: tuple[RenderedMessage, ...] = ()


class Handoff(_Model):
    """A human owns the case until release (produced by the `HANDOFF` node)."""

    kind: Literal["HANDOFF"] = "HANDOFF"
    node_id: str
    human_task_id: UUID | None = None
    reason_codes: tuple[str, ...] = ()
    messages: tuple[RenderedMessage, ...] = ()


EndStatus = Literal["COMPLETED", "FAILED", "CANCELLED"]
"""How a traversal ended."""
END_STATUSES: tuple[EndStatus, ...] = get_args(EndStatus)


class Completed(_Model):
    """The traversal ended: a `COMPLETE` sink, a `FAIL` sink or runtime failure, or a cancel."""

    kind: Literal["COMPLETED"] = "COMPLETED"
    status: EndStatus
    outcome: str | None = None
    """The root graph's `COMPLETE` outcome code (None when failed or cancelled)."""
    chat_status: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The `chat_status` that `COMPLETE` states. Left out when not stated, because
    outcomes are stored and an engine without the field refuses it."""
    reason: str | None = None
    messages: tuple[RenderedMessage, ...] = ()


type TraversalOutcome = Annotated[
    NeedInput | Waiting | Handoff | Completed, Field(discriminator="kind")
]

OUTCOME_ADAPTER: TypeAdapter[TraversalOutcome] = TypeAdapter(TraversalOutcome)
"""Validates and dumps outcomes (`OUTCOME_ADAPTER.dump_python(outcome, mode="json")`)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnResult:
    """The saved outcome of one delivered turn (`turn_result`): makes `deliver_turn` idempotent."""

    traversal_id: UUID
    turn_id: UUID
    tenant_id: str
    outcome: TraversalOutcome
    recorded_at: datetime
