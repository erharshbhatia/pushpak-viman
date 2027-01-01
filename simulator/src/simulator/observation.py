"""Snapshots of the simulated world, read through `SimulationProbe`, that the checks evaluate.

Reading is separated from checking so the evaluators in `assertions` are pure functions over
plain data (and testable without any world at all).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue

from engine.domain.traversal import TraversalStatus
from simulator.probe import (
    BindingRecord,
    DecisionRecord,
    Missing,
    PromptExpiry,
    Reply,
    SimulationProbe,
    ToolCallRecord,
)
from simulator.spec import AssertSpec, ExpectSpec


@dataclass(frozen=True, slots=True)
class TurnObservation:
    """What an `expect` sees: the current traversal and the replies since the last action."""

    cursor: str | None = None
    status: TraversalStatus | None = None
    last_edge: str | PromptExpiry | None = None
    ctx: dict[str, JsonValue | Missing] = field(default_factory=dict)
    binding: BindingRecord | None = None
    replies: tuple[Reply, ...] = ()


@dataclass(frozen=True, slots=True)
class FinalObservation:
    """What an `assert` sees: the whole scenario."""

    outcome: str | None = None
    outcomes: dict[str, str | None] = field(default_factory=dict)
    visits: tuple[str, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    decisions: tuple[DecisionRecord, ...] = ()
    created: dict[str, int] = field(default_factory=dict)


async def observe_turn(
    probe: SimulationProbe, spec: ExpectSpec, *, replies: Sequence[Reply]
) -> TurnObservation:
    """Read only what `spec` checks (probe reads may be queries)."""
    root = spec.root
    ctx = {path: await probe.read_ctx(path, root) for path in spec.ctx}
    return TurnObservation(
        cursor=await probe.cursor(root) if spec.cursor is not None else None,
        status=await probe.status(root) if spec.status is not None else None,
        last_edge=await probe.last_edge(root) if spec.last_edge is not None else None,
        ctx=ctx,
        binding=await probe.binding() if spec.binding is not None else None,
        replies=tuple(replies),
    )


async def observe_final(probe: SimulationProbe, spec: AssertSpec) -> FinalObservation:
    needs_visits = bool(spec.visited or spec.visit_count)
    return FinalObservation(
        outcome=await probe.outcome() if spec.outcome is not None else None,
        outcomes={root: await probe.outcome(root) for root in spec.outcomes},
        visits=tuple(await probe.visits()) if needs_visits else (),
        tool_calls=tuple(await probe.tool_calls()) if spec.tool_calls else (),
        decisions=tuple(await probe.decisions()) if spec.decisions else (),
        created={kind: await probe.created_count(kind) for kind in spec.created},
    )
