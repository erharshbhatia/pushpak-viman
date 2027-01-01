"""`NodeContext`: everything a node executor may read (no storage access).

The walker implements it per visit (`engine.runtime.context`). Facts come with provenance;
`evaluate` reads stale or missing facts as `UNKNOWN`.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.facts import Fact, FactSource
from engine.domain.ids import IdGenerator
from engine.domain.outcome import RenderedMessage
from engine.domain.placement import PlacedAnswer
from engine.domain.signal import StoredSignal
from engine.domain.traversal import SubgraphReturn, TraversalId
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.expr.port import Activation, CompiledExpr
from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.nodes.ports import NodeModels, RenderError, ScopedToolGateway, SlotExtractor


class NodeContext(Protocol):
    @property
    def graph(self) -> CompiledGraph: ...

    @property
    def node(self) -> CompiledNode: ...

    @property
    def traversal_id(self) -> TraversalId: ...

    @property
    def visit_seq(self) -> int: ...

    @property
    def frame_depth(self) -> int: ...

    @property
    def now(self) -> datetime: ...

    @property
    def ids(self) -> IdGenerator: ...

    @property
    def attempt(self) -> int:
        """Times this node has asked in the current frame (0 before the first ask; ID-6)."""
        ...

    @property
    def answer(self) -> Turn | None:
        """The turn offered to this node as the answer to its pending question."""
        ...

    @property
    def prompt_state(self) -> Mapping[str, JsonValue]:
        """The `Yield.state` saved with the question being answered (empty otherwise)."""
        ...

    @property
    def turn(self) -> Turn | None:
        """The turn that woke this traversal (readable as `turn` in expressions)."""
        ...

    @property
    def signal(self) -> StoredSignal | None:
        """The signal a wait node is resumed with (it matched the node's wait)."""
        ...

    @property
    def returned(self) -> SubgraphReturn | None:
        """For a `SUBGRAPH` node: the outcome and outputs of the subgraph it entered."""
        ...

    @property
    def facts(self) -> Mapping[str, Fact]:
        """The frame's `ctx` with provenance (including stale facts; see `is_fresh`)."""
        ...

    def is_fresh(self, slot: str) -> bool: ...

    def placed(self, slot: str | None = None) -> PlacedAnswer | None:
        """A fresh answer the placement reading found for this node's question on the run's
        objective, or None. With `slot`: the value found for this node's
        message value of that slot."""
        ...

    def fresh_fact(self, path: str) -> Fact | None:
        """The fact at a plain `ctx.<slot>` or `input.<name>` path with its provenance, or
        None when it is missing or stale (a question's carried value)."""
        ...

    def activation(self, *, local: Mapping[str, Value | Unknown] | None = None) -> Activation:
        """Values for expression evaluation; stale or missing facts are `UNKNOWN`."""
        ...

    def evaluate(
        self, key: str, *, local: Mapping[str, Value | Unknown] | None = None
    ) -> Value | Unknown:
        """Evaluate this node's compiled expression at `key` (`CompiledNode.exprs`).

        Raises `ExpressionEvaluationError` for failures other than `UNKNOWN`."""
        ...

    def evaluate_expr(
        self, expr: CompiledExpr, *, local: Mapping[str, Value | Unknown] | None = None
    ) -> Value | Unknown: ...

    def new_fact(
        self,
        path: str,
        value: Value,
        *,
        tool_call_id: UUID | None = None,
        source: FactSource | None = None,
        observed_at: datetime | None = None,
    ) -> Fact:
        """A fact for `ctx` path `path` observed now, with source and freshness taken from the
        graph's `context` declaration of its slot (`source` overrides the declared source)."""
        ...

    def render(self, response_id: str, *, item: Value = None) -> RenderedMessage | RenderError:
        """Render a response of this graph (`item` for per-option labels)."""
        ...

    @property
    def extractor(self) -> SlotExtractor: ...

    @property
    def tools(self) -> ScopedToolGateway | None:
        """The node's tools; None until a tool gateway is wired."""
        ...

    @property
    def models(self) -> NodeModels | None:
        """Model access; None until a model gateway is wired."""
        ...
