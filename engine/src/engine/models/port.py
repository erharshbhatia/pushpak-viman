"""Model gateway ports.

Every model call in the engine goes through `ModelClient` (one structured call) or
`AgentRunner` (a bounded agent loop over read-only tools). No vendor type crosses these
ports; adapters translate at the edge. Failures are values (`ModelFailure`, `AgentFailure`),
never exceptions; exceptions mean a bug or missing configuration (`ModelNotConfigured`).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from engine.domain.errors import EngineError
from engine.domain.model_call import ModelPurpose as ModelPurpose  # re-exported for callers
from engine.models.tiers import Tier, TierConfig
from engine.models.toolset import AgentToolset


class ModelNotConfigured(EngineError):
    """A model was called but the adapter has no credentials (set `GOOGLE_API_KEY`)."""


class ModelFailureKind(StrEnum):
    """Typed failures of a model call or agent run."""

    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    TRUNCATED = "TRUNCATED"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"
    # Transient: rate limit, server error, transport fault. Safe to retry later.
    UNAVAILABLE = "UNAVAILABLE"
    # Permanent for this request: the API refused it (bad key, unknown model, bad schema,
    # oversized input). Retrying the same request will fail again.
    REJECTED = "REJECTED"
    # Agent runs only: the model-round-trip or token budget ran out before a result.
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


@dataclass(frozen=True, slots=True, kw_only=True)
class Capabilities:
    """What an adapter can do; graph validation checks graph needs against it."""

    structured_output: bool
    image_input: bool
    tool_calling: bool
    parallel_tools: bool
    context_caching: bool
    max_context_tokens: int


@dataclass(frozen=True, slots=True)
class TextPart:
    text: str


@dataclass(frozen=True, slots=True)
class ImagePart:
    """An inline image (never stored; only its SHA-256 goes on the turn)."""

    data: bytes
    mime_type: str


type ContentPart = TextPart | ImagePart


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelCallScope:
    """Who a call belongs to, for the `model_call` audit row.

    Set `traversal_id` (+ `visit_seq`) for calls made inside a node, `conversation_id`
    (+ `turn_id`) for orchestrator binding-agent calls, or `author` for a builder authoring
    call; at least one owner is required. An authoring call belongs to no
    traversal or conversation, so it is logged, never stored in `model_call`.
    `prompt_ref` is `graph@version:prompt_id` or the engine prompt version.
    """

    tenant_id: str
    purpose: ModelPurpose
    prompt_ref: str
    traversal_id: UUID | None = None
    visit_seq: int | None = None
    conversation_id: UUID | None = None
    turn_id: UUID | None = None
    author: str | None = None
    """Who asked, for a builder authoring call (the `X-Actor` of the request)."""

    def __post_init__(self) -> None:
        if self.traversal_id is None and self.conversation_id is None and self.author is None:
            raise ValueError("ModelCallScope needs a traversal_id, a conversation_id or an author")

    @property
    def is_authoring(self) -> bool:
        """An authoring call: no traversal or conversation owns it (not stored)."""
        return self.traversal_id is None and self.conversation_id is None


@dataclass(frozen=True, slots=True, kw_only=True)
class Usage:
    """Token counts of one call (or summed over an agent run)."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    thinking_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
            thinking_tokens=self.thinking_tokens + other.thinking_tokens,
        )

    @property
    def total_tokens(self) -> int:
        """Every token once: cached tokens are part of the input, thinking is not of the output."""
        return self.input_tokens + self.output_tokens + self.thinking_tokens


@dataclass(frozen=True, slots=True, kw_only=True)
class StructuredRequest[T: BaseModel]:
    """One structured call. Prompt layout is stable prefix first, volatile context last.

    `system_prompt` (engine rules) and `instructions` (graph prompt) are the cacheable prefix;
    `context` holds the per-call text and images.
    """

    tier: Tier
    output_schema: type[T]
    instructions: str
    context: Sequence[ContentPart]
    scope: ModelCallScope
    system_prompt: str | None = None
    # Caps each attempt below the tier timeout (the agent runner's fallback uses the run's
    # remaining wall-clock budget).
    timeout_s: float | None = None
    response_schema: Mapping[str, Any] | None = None
    """The JSON schema the model is given for its answer, a narrowing of `output_schema`
    (ids limited to the ones listed for this call). None = `output_schema`'s own.
    The answer is still validated against `output_schema`."""
    repair: bool = True
    """Ask once more when the answer does not match the schema. Off for a caller that has
    budget for exactly one model call."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelSuccess[T: BaseModel]:
    value: T
    usage: Usage
    model_id: str
    finish_reason: str
    repaired: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelFailure:
    kind: ModelFailureKind
    detail: str
    usage: Usage = field(default_factory=Usage)
    model_id: str = ""
    finish_reason: str = ""


type ModelResult[T: BaseModel] = ModelSuccess[T] | ModelFailure


class ModelClient(Protocol):
    """Structured model calls: text and/or images in, a validated `T` or a typed failure out."""

    @property
    def capabilities(self) -> Capabilities: ...

    async def structured[T: BaseModel](self, req: StructuredRequest[T]) -> ModelResult[T]:
        """Never raises for model behaviour or transport faults (those are `ModelFailure`).

        Raises `ModelNotConfigured` when no credentials are set. Not idempotent: each call is
        a new paid request, recorded through the adapter's `ModelCallRecorder`.
        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentBudget:
    """Caps for one agent run. `submit_result` does not count as a tool call."""

    max_tool_calls: int
    max_model_calls: int
    timeout_s: float
    max_tokens: int | None = None
    """Tokens of the run (`Usage.total_tokens` summed over its model calls). Usage is known only
    after a call, so the call that crosses the limit is the last one: a result it submitted is
    kept, otherwise the run ends `BUDGET_EXCEEDED`. None = no limit."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentRequest[T: BaseModel]:
    """One bounded agent run: goal `instructions`, the per-run `input`, and a typed output."""

    tier: Tier
    output_schema: type[T]
    instructions: str
    input: str
    budget: AgentBudget
    scope: ModelCallScope
    model: TierConfig | None = None
    """Run on this model instead of the tier's (a fallback model of a chain);
    `tier` stays the audit label. None = the tier's configured model."""
    declared_schema: Mapping[str, Any] | None = None
    """The JSON schema the model is given for its result (`submit_result`'s
    parameters), a narrowing of `output_schema` for this run (enums of the ids it may use).
    None = `output_schema`'s own. The result is still validated against `output_schema`."""
    check: Callable[[T], str | None] | None = None
    """A check of a result that passed `output_schema`. A message goes back to the
    model once, as a schema error does, for one corrected result; a result that fails it again
    is accepted as it is (the caller treats what the check flags as absent). Never makes a
    run fail."""
    forced_submit: bool = False
    """A run with no tools must answer by calling `submit_result` (Gemini
    function-calling mode ANY), so the declared schema is followed. Off for runs with tools."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentToolCallRecord:
    """One tool call the agent made, in order. `evidence_ref` is the toolset's call id."""

    seq: int
    name: str
    ok: bool
    evidence_ref: str | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentSuccess[T: BaseModel]:
    value: T
    tool_calls: tuple[AgentToolCallRecord, ...]
    usage: Usage
    model_id: str
    model_calls: int
    # True when the run ended without `submit_result` and the value came from a
    # `ModelClient.structured()` call over the transcript.
    used_fallback: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentFailure:
    kind: ModelFailureKind
    detail: str
    tool_calls: tuple[AgentToolCallRecord, ...] = ()
    usage: Usage = field(default_factory=Usage)
    model_id: str = ""
    model_calls: int = 0
    """Model round trips spent before the run failed (reported per turn)."""


type AgentResult[T: BaseModel] = AgentSuccess[T] | AgentFailure


class AgentRunner(Protocol):
    """A bounded agent loop over the read-only tools of an `AgentToolset`."""

    @property
    def capabilities(self) -> Capabilities: ...

    async def run[T: BaseModel](self, req: AgentRequest[T], tools: AgentToolset) -> AgentResult[T]:
        """Run once, ephemerally; nothing is persisted by the agent SDK.

        Enforces the tool allow-list (only `tools.specs()` plus `submit_result`), the tool-call,
        model-call, token, and wall-clock budgets. Never raises for model or tool behaviour; raises
        `ModelNotConfigured` when no credentials are set.
        """
        ...
