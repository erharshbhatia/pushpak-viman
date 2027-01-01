"""Hands a scenario's `start_inputs:` to the first start of the graph under test.

Wraps the runtime the conversation layer starts runs with. In production the orchestrator
fills start inputs from the reading, the objective, the confirmed account and offers;
a scenario states them instead, and the runtime checks them the same way
(`StartInputRejected` on a value production would refuse).
"""

from collections.abc import Mapping
from dataclasses import replace

from engine.domain.clock import Clock
from engine.domain.facts import Carried, Fact, Provenance
from engine.domain.outcome import TraversalOutcome
from engine.domain.signal import Signal
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn
from engine.domain.values import decode_value
from engine.expr.unknown import Unknown
from engine.graph.compiled import GraphRef
from engine.graph.registry import GraphRegistry
from engine.runtime.jumps import VisitedMenu
from engine.runtime.port import (
    CancelResult,
    GraphRuntime,
    HumanRequestNotAllowed,
    JumpRefused,
    SignalAccepted,
    StartRequest,
    StartResult,
    TraversalView,
)
from simulator.spec.start_inputs import StartInputSpec


class ScenarioStartInputs:
    """A `GraphRuntime` that adds the armed inputs to the first start of one root graph."""

    def __init__(self, inner: GraphRuntime, *, graphs: GraphRegistry, clock: Clock) -> None:
        self._inner = inner
        self._graphs = graphs
        self._clock = clock
        self._graph_id: str | None = None
        self._inputs: Mapping[str, StartInputSpec] = {}

    def arm(self, graph_id: str, inputs: Mapping[str, StartInputSpec]) -> str | None:
        """Arm the inputs for the next start of `graph_id`, or say why they cannot cross:
        only names the graph's active version declares in `accepts` do."""
        active = self._graphs.snapshot.active.get(graph_id)
        graph = self._graphs.get(active) if active is not None else None
        accepted = graph.spec.accepted_slots() if graph is not None else {}
        undeclared = sorted(set(inputs) - set(accepted))
        if undeclared:
            return (
                f"`start_inputs:` names {', '.join(undeclared)}, which graph '{graph_id}' does "
                "not declare in `accepts`; only declared names cross"
            )
        self._graph_id, self._inputs = graph_id, dict(inputs)
        return None

    async def start_traversal(self, request: StartRequest) -> StartResult:
        ref = GraphRef.parse(request.graph)
        if self._graph_id is None or ref is None or ref.id != self._graph_id:
            return await self._inner.start_traversal(request)
        self._graph_id = None  # armed for one start only, even one that brings its own inputs
        if request.inputs:
            return await self._inner.start_traversal(request)
        inputs = self._facts(self._graphs.require(ref).spec.accepted_slots())
        return await self._inner.start_traversal(replace(request, inputs=inputs))

    def _facts(self, slots: Mapping[str, str]) -> dict[str, Fact]:
        now = self._clock.now()
        facts: dict[str, Fact] = {}
        for name, spec in self._inputs.items():
            value = decode_value(spec.value)  # plain JSON; the start check converts the type
            if isinstance(value, Unknown):
                continue
            provenance = Provenance(
                source=spec.source,
                observed_at=now,
                carried=Carried(origin=spec.origin, ref=spec.ref),
            )
            facts[slots[name]] = Fact(value=value, provenance=provenance)
        return facts

    async def deliver_turn(self, traversal_id: TraversalId, turn: Turn) -> TraversalOutcome:
        return await self._inner.deliver_turn(traversal_id, turn)

    async def signal(self, traversal_id: TraversalId, signal: Signal) -> SignalAccepted:
        return await self._inner.signal(traversal_id, signal)

    async def cancel(self, traversal_id: TraversalId, reason: str) -> CancelResult:
        return await self._inner.cancel(traversal_id, reason)

    async def request_human(
        self, traversal_id: TraversalId, turn: Turn
    ) -> TraversalOutcome | HumanRequestNotAllowed:
        return await self._inner.request_human(traversal_id, turn)

    async def menus(self, traversal_id: TraversalId) -> tuple[VisitedMenu, ...]:
        return await self._inner.menus(traversal_id)

    async def jump(
        self, traversal_id: TraversalId, turn: Turn, menu: str
    ) -> TraversalOutcome | JumpRefused:
        return await self._inner.jump(traversal_id, turn, menu)

    async def get(self, traversal_id: TraversalId) -> TraversalView | None:
        return await self._inner.get(traversal_id)
