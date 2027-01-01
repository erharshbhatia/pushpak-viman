"""Ports node executors use, implemented outside `engine.nodes`.

- `TemplateRenderer`: renders a response (the default is a Jinja sandbox renderer).
- `SlotExtractor`: turns a customer turn into a candidate slot value (`COLLECT`). The default
  is deterministic (pattern / whole text); `ModelAssistedSlotExtractor` adds the model.
- `ScopedToolGateway`: the tools one node may call (reads, ACT writes, correlations);
  implements it (`engine.tools.scoped.ScopedTools`).
- `NodeModels`: model access for one node visit; implemented by `engine.models.node_scope`.
Executors receive them through `NodeContext`; bootstrap chooses the implementations.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import BaseModel

from engine.domain.turn import Turn
from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import CompiledResponse
from engine.graph.spec.nodes.collect import SlotSpec
from engine.graph.tools import Callback
from engine.models.port import AgentBudget, AgentResult, ContentPart, ModelPurpose, ModelResult
from engine.models.tiers import Tier
from engine.models.toolset import AgentToolset
from engine.tools.results import ActOutcome, Correlated, ToolResult


@dataclass(frozen=True, slots=True)
class RenderError:
    """A response could not be rendered (missing or `UNKNOWN` variable, bad filter input)."""

    message: str

    def fail_reason(self, what: str) -> str:
        """The `Fail` reason of a node whose text `what` (e.g. `response 'x'`) did not
        render; the builder recognises it by `NOT_RENDERED`."""
        return f"{what} {NOT_RENDERED}: {self.message}"


NOT_RENDERED = "could not be rendered"


class TemplateRenderer(Protocol):
    def render(
        self,
        response: CompiledResponse,
        variables: Mapping[str, Value | Unknown],
        *,
        language: str,
        channel: str,
    ) -> str | RenderError:
        """Render a `TEMPLATE` response (or an `LLM_PHRASED` one's fallback) with the
        channel → `default` and language → `en` fallbacks (graph-format §8). A missing or
        `UNKNOWN` variable is an error, never a blank."""
        ...


@dataclass(frozen=True, slots=True)
class SlotValue:
    value: Value


@dataclass(frozen=True, slots=True)
class NoSlotValue:
    reason: str


type SlotExtraction = SlotValue | NoSlotValue


class SlotExtractor(Protocol):
    async def extract(
        self, slot: SlotSpec, turn: Turn, *, models: "StructuredModels | None" = None
    ) -> SlotExtraction:
        """A candidate value for `slot` from `turn`, converted to the slot's type, or why
        there is none. `models` is the visit's model access (for `extract: auto|model`; model
        calls are audited against the visit). Validation (`slot.validate`) is the executor's
        job."""
        ...


class ScopedToolGateway(Protocol):
    """The tool gateway narrowed to the tools one node declares, for one visit. Storage stays
    behind it: reads record their evidence, writes run the ACT protocol."""

    @property
    def tools(self) -> frozenset[str]:
        """Names of the operations this node may call."""
        ...

    async def call(
        self, name: str, request: Mapping[str, object], *, deadline: datetime | None = None
    ) -> ToolResult:
        """A read. The result carries the `tool_call_id` of its evidence row. Never raises for
        business or integration failures; an undeclared tool fails `NOT_READY` uncalled."""
        ...

    async def act(
        self,
        name: str,
        request: Mapping[str, object],
        *,
        idempotency_key: str,
        deadline: datetime | None = None,
    ) -> ActOutcome:
        """A write through the ACT protocol: CONFIRMED / FAILED / UNKNOWN after reconciling;
        a key seen before returns its stored outcome without calling."""
        ...

    async def correlate(self, *, source: str, key: str) -> Correlated:
        """Register `(source, key)` → this traversal for event callbacks (idempotent)."""
        ...

    def callbacks(self, name: str) -> tuple[Callback, ...]:
        """The status updates operation `name` declares it starts; empty for an
        unknown operation or one that declares none."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeModelRequest[T: BaseModel]:
    """One structured model call made by a node. The visit scope (tenant, traversal, visit)
    and the engine system prompt are added by `NodeModels`; `prompt_ref` is
    `graph@version:prompt_id` (or the engine prompt version for engine prompts)."""

    tier: Tier
    purpose: ModelPurpose
    prompt_ref: str
    output_schema: type[T]
    instructions: str
    context: Sequence[ContentPart]


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeAgentRequest[T: BaseModel]:
    """One bounded agent run made by a node. `NodeModels` adds the visit scope and the engine's
    rules; `goal` is the graph's prompt, `input` the run's own data as text."""

    prompt_ref: str
    output_schema: type[T]
    goal: str
    input: str
    budget: AgentBudget
    check: Callable[[T], str | None] | None = None
    """See `AgentRequest.check`: one correction, then the result is returned as it is."""


class StructuredModels(Protocol):
    """Structured model calls for one node visit, each audited against the visit. All that
    slot extraction needs."""

    @property
    def tiers(self) -> frozenset[str]:
        """Names of the configured model tiers."""
        ...

    async def structured[T: BaseModel](self, request: NodeModelRequest[T]) -> ModelResult[T]:
        """A validated `T` or a typed `ModelFailure` (never raises for model behaviour;
        raises `ModelNotConfigured` without credentials)."""
        ...


class NodeModels(StructuredModels, Protocol):
    """Model access for one node visit: structured calls and agent runs."""

    @property
    def agent_budget(self) -> AgentBudget:
        """The most one agent run of a node may use; a node may only lower it."""
        ...

    async def agent[T: BaseModel](
        self, request: NodeAgentRequest[T], tools: AgentToolset
    ) -> AgentResult[T]:
        """An agent run over `tools`: a validated `T` or a typed `AgentFailure` (raises as
        `structured` does). Not idempotent: each run is new paid calls."""
        ...
