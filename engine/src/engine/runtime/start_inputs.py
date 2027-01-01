"""The check every start input passes, at fill time and again at start.

A start input is a full fact (value and provenance) bound for one declared `ctx` slot. It is
taken only when its value fits the slot's type, its source may enter the slot
(`source_allowed`: a value the customer typed never stands in for verified data), the slot is
not `REALTIME`, and it is fresh under the slot's own freshness window. The fact that enters
keeps its source, observed time and carried origin, and takes the slot's window.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from enum import StrEnum

from engine.domain.errors import EngineError
from engine.domain.facts import Fact, source_allowed
from engine.graph.spec.context import REALTIME, ContextSlotSpec, freshness_max_age
from engine.graph.types import TypeDef
from engine.nodes.value_fit import Misfit, fit_value


class StartInputProblem(StrEnum):
    NOT_ACCEPTED = "NOT_ACCEPTED"
    """The graph does not take a start input into this slot."""
    TYPE_MISMATCH = "TYPE_MISMATCH"
    SOURCE_NOT_ALLOWED = "SOURCE_NOT_ALLOWED"
    STALE = "STALE"
    REALTIME_SLOT = "REALTIME_SLOT"


class StartInputRejected(EngineError):
    """A start carried an input that fails its check; nothing was written.

    The orchestrator checks every input before it starts a run, so this is a bug there; the
    caller logs it and starts again with no inputs (the start itself is not lost)."""

    def __init__(self, graph: str, problems: Mapping[str, StartInputProblem]) -> None:
        self.graph = graph
        self.problems = dict(problems)
        listed = ", ".join(f"{slot}: {problem}" for slot, problem in sorted(problems.items()))
        super().__init__(f"{graph} refused start inputs ({listed})")


def check_start_input(
    slot: ContextSlotSpec, fact: Fact, *, types: Mapping[str, TypeDef], now: datetime
) -> Fact | StartInputProblem:
    """`fact` as it enters `slot` (its value converted to the slot's type and its freshness
    the slot's window), or the first problem found."""
    if slot.freshness == REALTIME:
        return StartInputProblem.REALTIME_SLOT
    fitted = fit_value(slot.type, fact.value, types)
    if isinstance(fitted, Misfit):
        return StartInputProblem.TYPE_MISMATCH
    provenance = fact.provenance
    if not source_allowed(slot.source, provenance.source):
        return StartInputProblem.SOURCE_NOT_ALLOWED
    max_age = freshness_max_age(slot.freshness)
    # A REALTIME fact was read in another wake: it is never fresh at a start (V010).
    if provenance.realtime or (max_age is not None and now - provenance.observed_at > max_age):
        return StartInputProblem.STALE
    return Fact(value=fitted, provenance=replace(provenance, max_age=max_age, realtime=False))
