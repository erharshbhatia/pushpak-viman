"""Request and response models of `/v1/builder/previews*`.

Feeds have the `/v1/chat` shape (`chat_models.py`) so the builder UI's chat panel renders
both with the same code; a preview message's `meta` adds `target_ref` (what ran: `id@version`
or `id@draft:<revision>`) and `node_id` (the node that asked, when the reply offers its
options), so the trace can open the right graph and focus a canvas node.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from engine.application.builder.ports import RESERVED_MESSAGE_PREFIX
from engine.application.builder.preview_failures import FailureCode
from engine.domain.preview import TargetKind, TestChatMode
from engine.domain.test_chat_transcript import TranscriptEnd
from engine.entrypoints.api.chat_models import ChatMessage, MessageMeta
from engine.entrypoints.api.problems import DiagnosticOut

_GRAPH_ID = Field(min_length=1, max_length=128)
_TOKEN = Field(min_length=1, max_length=128)


class _Request(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DraftTargetIn(_Request):
    kind: Literal["draft"]
    graph_id: str = _GRAPH_ID
    revision: int | None = Field(default=None, ge=1)
    """The draft revision the author saw; it must still be the current one (else 409)."""


class VersionTargetIn(_Request):
    kind: Literal["version"]
    graph_id: str = _GRAPH_ID
    version: int = Field(ge=1)


type PreviewTargetIn = Annotated[DraftTargetIn | VersionTargetIn, Field(discriminator="kind")]


class StartIn(_Request):
    intent: str = _TOKEN


class ViaIn(_Request):
    caller: str = Field(min_length=3, max_length=160, pattern=r"^[^@\s]+@[0-9]+$")
    """A stored root graph version (`id@version`) that pins the subgraph target."""


class PreviewCreateRequest(_Request):
    target: PreviewTargetIn
    mode: TestChatMode = TestChatMode.PREVIEW
    channel: str = Field(default="web", min_length=1, max_length=32)
    fixture: str | None = Field(default=None, min_length=1, max_length=128)
    """The mock's data set (`GET /previews/options`); omitted: every fixture is loaded."""
    user_key: str | None = Field(default=None, min_length=1, max_length=64)
    """The customer (channel key); omitted: the fixture's first customer."""
    start: StartIn | None = None
    """Press the menu choice of this intent once the conversation is open."""
    inputs: dict[str, JsonValue] = Field(default_factory=dict)
    """SUBGRAPH targets: values for the target's `interface.inputs` (the harness root)."""
    via: ViaIn | None = None
    """SUBGRAPH targets: run through this caller instead of the harness root."""


class ConversationRequest(_Request):
    new: bool = False
    """Close the open conversation first (tests continuity)."""


class PreviewTurnRequest(_Request):
    message_id: str = Field(min_length=1, max_length=128)
    """The client's unique id for the message; a repeat is a duplicate (stored reply). Ids
    starting `preview:` are the world's own (`RESERVED_MESSAGE_PREFIX`)."""
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    button: str | None = Field(default=None, min_length=1, max_length=200)
    after: UUID | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.text is None) == (self.button is None):
            raise ValueError("send exactly one of `text` or `button`")
        if self.message_id.startswith(RESERVED_MESSAGE_PREFIX):
            raise ValueError(f"message ids starting {RESERVED_MESSAGE_PREFIX!r} are reserved")
        return self


class PreviewEventRequest(_Request):
    source: str = _TOKEN
    status: str = _TOKEN
    key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="The correlation key the event carries. Omitted: the key the conversation "
        "is waiting on (the reference the waiting traversal's write registered for this "
        "source), else the mock's latest record of the source",
    )
    after: UUID | None = None


class ClockRequest(_Request):
    advance: str = Field(min_length=2, max_length=32, examples=["15m", "2h", "1d"])
    """A duration (`30s`, `15m`, `2h`, `3d`, `1h30m`), greater than 0 and at most 30d."""
    after: UUID | None = None


class PreviewTargetOut(BaseModel):
    kind: Literal["draft", "version"]
    graph_id: str
    graph_kind: Literal["ROOT", "SUBGRAPH"]
    version: int | None
    """VERSION targets: the stored version."""
    revision: int | None
    """DRAFT targets: the draft revision copied into the world."""
    checksum: str | None
    """The stored row's checksum (VERSION) or the draft copy's candidate checksum (DRAFT)."""
    installed_as: str
    """`id@version` the target runs as in its world (a draft: its next version, or the
    version it stands in for when it is a subgraph)."""
    target_ref: str
    """`id@version`, or `id@draft:<revision>`."""
    retired: bool


class PreviewWorldOut(BaseModel):
    channel: str
    fixture: str | None
    user_key: str
    clock_at: datetime
    graphs: list[str]
    """Every `id@version` the world holds."""
    active: list[str]
    """The world's active roots (`id@version`): what its routing offers."""
    via: str | None
    harness: str | None


class PreviewFailureOut(BaseModel):
    """Why a traversal of the preview stopped, in plain words."""

    node_id: str
    """The node it stopped at (in `graph`)."""
    reason_code: FailureCode
    message: str
    """One plain sentence for the author."""
    graph: str
    """`id@version` (world-local) of the graph the node belongs to."""
    target_ref: str | None
    """`graph` as the builder names it: the target's `target_ref` (`id@draft:<revision>`
    for the draft), any other graph `id@version`."""
    node_type: str
    traversal_id: UUID
    detail: str
    """The runtime's own reason (developer wording), for "Details"."""
    at: datetime


class PreviewSessionOut(BaseModel):
    preview_id: UUID
    mode: TestChatMode = TestChatMode.PREVIEW
    target: PreviewTargetOut
    installed_as: str
    world: PreviewWorldOut
    notes: list[str]
    stale: bool
    """DRAFT targets: the live draft changed or was deleted since the copy."""
    current_revision: int | None
    """DRAFT targets: the live draft's revision now (None: deleted)."""
    created_at: datetime
    created_by: str
    last_used_at: datetime
    expires_at: datetime
    turns: int
    turns_left: int
    model_calls: int
    failure: PreviewFailureOut | None = None
    """The latest traversal of the preview that failed; None: none has."""
    draft_errors: list[DiagnosticOut] = []
    """DRAFT targets: validation errors that did not block the preview; the run
    stops at the node where one bites. Publishing still needs none."""


class PreviewMessageMeta(MessageMeta):
    target_ref: str | None = None
    """What ran for `target_graph` in this world: `id@version`, or `id@draft:<revision>` (the
    world's own ref, not the world-local version `/v1/chat` would show)."""
    node_id: str | None = None
    """The node whose options this reply offers, when it offers any."""


class PreviewChatMessage(ChatMessage):
    meta: PreviewMessageMeta | None = None


class PreviewChatFeed(BaseModel):
    conversation_id: UUID
    cursor: UUID | None
    messages: list[PreviewChatMessage]
    failure: PreviewFailureOut | None = None
    """A traversal failed during this action: where and why. None: none did."""


class PreviewStartedOut(PreviewChatFeed):
    """The opening feed (and the reply to `start`), with the session it belongs to."""

    preview_id: UUID
    target: PreviewTargetOut
    stale: bool
    session: PreviewSessionOut


class PreviewTurnOut(PreviewChatFeed):
    duplicate: bool
    queued: bool
    session: PreviewSessionOut


class PreviewListOut(BaseModel):
    items: list[PreviewSessionOut]


class TranscriptMessage(PreviewChatMessage):
    conversation_id: UUID
    """A test chat can open more than one conversation (`Start again`)."""


class TestChatSummaryOut(BaseModel):
    """A test chat's transcript without its messages."""

    __test__ = False

    preview_id: UUID
    mode: TestChatMode
    target_kind: TargetKind
    graph_id: str
    target_ref: str
    """What ran: `id@version`, or `id@draft:<revision>` for a draft copy."""
    channel: str
    fixture: str | None
    created_by: str
    started_at: datetime
    ended_at: datetime | None
    """None: the test chat is still open."""
    end_reason: TranscriptEnd | None
    turns: int
    """Turns sent after the chat opened (the preview's turn count)."""
    customer_messages: int
    """Every message the customer sent, the opening menu choice included."""


class TestChatTranscriptOut(TestChatSummaryOut):
    messages: list[TranscriptMessage]
    unreadable_messages: int = 0
    """Saved entries left out because they no longer parse (a message model changed)."""


class TestChatHistoryOut(BaseModel):
    items: list[TestChatSummaryOut]
    next_cursor: str | None


class PreviewEndedOut(BaseModel):
    preview_id: UUID
    ended: Literal[True] = True


class ClockOut(BaseModel):
    clock_at: datetime
    feed: PreviewChatFeed


class FixtureCoversOut(BaseModel):
    intents: list[str]
    """Root intents the test customer is meant to start."""
    tools: list[str]
    """Operations the test customer has data for."""


class FixtureOut(BaseModel):
    id: str
    title: str
    """The fixture's long description."""
    summary: str | None = None
    """One plain sentence about the test customer."""
    covers: FixtureCoversOut = Field(default_factory=lambda: FixtureCoversOut(intents=[], tools=[]))


class CustomerOut(BaseModel):
    fixture: str
    user_key: str
    label: str
    summary: str | None = None
    """Its fixture's summary."""


class EventSourceOptionOut(BaseModel):
    name: str
    statuses: list[str]
    title: str | None = None
    """The source's plain name (`/catalog/event-sources`), when configured."""
    payload_type: str | None = None
    """The graph type of the event's body, when known."""
    status_labels: dict[str, str] = Field(default_factory=dict)
    """A plain label per status, where the body model declares one."""


class PreviewLimitsOut(BaseModel):
    ttl_s: float
    max_sessions: int
    max_turns: int


class PreviewOptionsOut(BaseModel):
    configured: bool
    connected_configured: bool = False
    connected_channels: list[str] = []
    connected_tools: list[str] = []
    model_configured: bool
    channels: list[str]
    fixtures: list[FixtureOut]
    customers: list[CustomerOut]
    event_sources: list[EventSourceOptionOut]
    limits: PreviewLimitsOut


class FrameOut(BaseModel):
    graph: str
    cursor: str


class TraversalOut(BaseModel):
    id: UUID
    graph: str
    status: str
    cursor: str
    """The top frame's node."""
    frames: list[FrameOut]
    outcome: str | None
    failure: PreviewFailureOut | None = None
    """FAILED traversals: where and why, in plain words."""


class VisitOut(BaseModel):
    seq: int
    depth: int
    graph: str
    node_id: str
    node_title: str | None = None
    """The node's display title, when it has one."""
    node_type: str
    status: str
    edge_label: str | None
    to_node_id: str | None
    started_at: datetime
    ended_at: datetime
    reason: str | None = None
    """FAILED visits: the runtime's recorded reason."""
    input: dict[str, JsonValue] = Field(default_factory=dict)
    """The frame's `ctx` at entry, rebuilt from the visit log (`application/visit_values`)."""
    output: JsonValue = None
    """The node's own result (what its edge guards read as `result`)."""
    writes: dict[str, JsonValue] = Field(default_factory=dict)
    """The `ctx` paths the visit set (null: cleared)."""
    audit: dict[str, JsonValue] = Field(default_factory=dict)
    messages_sent: int = 0


class ToolCallOut(BaseModel):
    tool: str
    node_id: str
    visit_seq: int
    """The visit that made the call."""
    op_class: str
    status: str
    outcome: str | None
    """The failure category or business reason, when the call did not succeed."""
    at: datetime
    latency_ms: int | None
    request: JsonValue = None
    """What was sent, as the call's evidence holds it (redacted at write time), cut for size."""
    response: JsonValue = None
    mock: Literal[True] = True
    """Every tool call in a preview world reaches a mock system."""


class DecisionOut(BaseModel):
    node_id: str
    visit_seq: int
    policy_id: str
    matched_rule: str | None
    is_unknown: bool
    inputs: dict[str, JsonValue] = Field(default_factory=dict)
    """What the policy read."""
    outcome: dict[str, JsonValue]
    decided_at: datetime


class ModelCallOut(BaseModel):
    visit_seq: int | None = None
    """The visit that made the call; None for the turn's own understanding."""
    tier: str
    model: str
    purpose: str
    latency_ms: int
    stop_reason: str
    at: datetime


class TraversalReportOut(BaseModel):
    traversal: TraversalOut
    visits: list[VisitOut]
    tool_calls: list[ToolCallOut]
    decisions: list[DecisionOut]
    model_calls: list[ModelCallOut]
