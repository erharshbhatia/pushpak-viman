"""What a new run starts with: the `StartInputs` port, filled at each start.

Dispatch asks the port, after the objective is recorded and before `Objectives.start`, for
the facts the starting graph accepts and an audit of where each came from; the audit is
stored as `turn.understanding.start_inputs` at the turn's final save. `NoStartInputs` passes
nothing (every graph starts as before). `DeclaredStartInputs` loads what the pure fill
(`start_input_fill.fill_start_inputs`) needs: the starting graph, the request's details, the
objective's details, the confirmed account, and the offers of the related finished run.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

import structlog

from engine.conversation.evidence import said_in
from engine.conversation.objectives import Objective, Objectives
from engine.conversation.reading import Request
from engine.conversation.start_input_fill import RelatedRun, StartSources, fill_start_inputs
from engine.domain.case import CaseId
from engine.domain.conversation import ConversationId, ConversationState
from engine.domain.facts import Fact
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.registry import UnknownGraph
from engine.graph.vocabulary import Vocabulary
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.routing.catalog import IntentEntry
from engine.runtime.graphs import GraphSource
from engine.runtime.offers import offered_facts

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class StartFill:
    inputs: Mapping[str, Fact] = field(default_factory=lambda: MappingProxyType({}))
    """Keyed by ctx slot, ready for `StartRequest.inputs`."""
    audit: Mapping[str, JsonValue] = field(default_factory=lambda: MappingProxyType({}))
    """Per name: origin, ref, source, observed time; rejected candidates; no PII values."""


NO_FILL = StartFill()


class StartInputs(Protocol):
    async def fill(
        self,
        *,
        entry: IntentEntry,
        request: Request | None,
        objective: Objective,
        state: ConversationState,
        turn: Turn,
        conversation_id: ConversationId,
        now: datetime,
    ) -> StartFill:
        """`request` is the reading's request that starts the run (None when the run starts
        from a button, a confirmed repeat or a queued objective)."""
        ...


class NoStartInputs:
    """Implements `StartInputs`: nothing is passed."""

    async def fill(
        self,
        *,
        entry: IntentEntry,
        request: Request | None,
        objective: Objective,
        state: ConversationState,
        turn: Turn,
        conversation_id: ConversationId,
        now: datetime,
    ) -> StartFill:
        return NO_FILL


class DeclaredStartInputs:
    """Implements `StartInputs` from the starting graph's `accepts`."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        graphs: GraphSource,
        objectives: Objectives,
        vocabulary: Vocabulary,
    ) -> None:
        self._uow_factory = uow_factory
        self._graphs = graphs
        self._objectives = objectives
        self._vocabulary = vocabulary

    async def fill(
        self,
        *,
        entry: IntentEntry,
        request: Request | None,
        objective: Objective,
        state: ConversationState,
        turn: Turn,
        conversation_id: ConversationId,
        now: datetime,
    ) -> StartFill:
        graph = self._graph(entry.graph)
        if graph is None or not graph.spec.accepts:
            return NO_FILL
        # Only the request this start serves speaks for it; another intent's details never do.
        own = request if request is not None and request.intent == entry.intent else None
        refers_to = _case_id(own.refers_to) if own is not None else None
        sources = StartSources(
            turn_id=turn.id,
            reading=_said(own.details, turn.text) if own is not None else {},
            objective_id=objective.id,
            objective_details=objective.details,
            objective_opened_at=objective.opened_at,
            confirmation=state.confirmed_customer,
            related=await self._related(
                objective.id,
                refers_to=refers_to,
                conversation_id=conversation_id,
                customer_ref=state.confirmed_ref,
                now=now,
            ),
        )
        result = fill_start_inputs(graph, sources, vocabulary=self._vocabulary, now=now)
        if result.vocabulary_mismatch:
            log.warning(
                "start_inputs.vocabulary_mismatch",
                graph=str(graph.ref),
                names=list(result.vocabulary_mismatch),
            )
        return StartFill(inputs=result.inputs, audit=result.audit(self._vocabulary))

    def _graph(self, ref: str) -> CompiledGraph | None:
        parsed = GraphRef.parse(ref)
        if parsed is None:
            return None
        try:
            return self._graphs.require(parsed)
        except UnknownGraph:
            return None

    async def _related(
        self,
        objective: CaseId,
        *,
        refers_to: CaseId | None,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> RelatedRun | None:
        run_id = await self._objectives.related_run(
            objective,
            refers_to=refers_to,
            conversation_id=conversation_id,
            customer_ref=customer_ref,
            now=now,
        )
        if run_id is None:
            return None
        async with self._uow_factory() as uow:
            run = await uow.traversals.get(run_id)
            case = await uow.cases.get(run.case_id) if run is not None else None
        if run is None:
            return None
        ran = self._graph(str(GraphRef(run.graph_id, run.graph_version)))
        if ran is None:
            return None
        offered = offered_facts(ran, run, now=now)
        return RelatedRun(
            traversal_id=run.id,
            customer_ref=case.customer_ref if case is not None else None,
            offers=offered.facts,
            withheld=offered.withheld,
        )


def _said(details: Mapping[str, str], text: str | None) -> dict[str, JsonValue]:
    """Rule 4 (1) is "the reading of the current message": a detail whose words are not in
    this message (the model took it from an older turn) is not a candidate."""
    return {name: value for name, value in details.items() if said_in(value, text)}


def _case_id(value: str | None) -> CaseId | None:
    if not value:
        return None
    try:
        return CaseId(UUID(value))
    except ValueError:
        return None
