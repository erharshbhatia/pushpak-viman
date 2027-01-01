"""Objectives: one `support_case` row per thing the customer wants.

`Objectives` is the port the conversation layer uses to read, open, amend, start, stop and
match objectives; `ObjectiveBook` implements it on repositories and the graph runtime.
`record`, `amend` and `start` each commit in their own unit of work before the run that
needs the row starts (the run references it); they never join the turn's final save.
`ObjectiveBook.start` is the only place the conversation layer starts a traversal, and only
the dispatcher calls it for turns.

An objective's status is kept true by its runs (`case_status.CaseStatusListener`); what the
book adds is read from `traversal`: the live run, the last run and when runs ended. Nothing
here is tenant- or workflow-specific: `intent` and `details` are opaque.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

from engine.conversation.placed_carry import (
    CarryScope,
    EarlierObjective,
    carried,
    source_of,
)
from engine.domain.case import ACTIVE_CASE_STATUSES, Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import Clock
from engine.domain.conversation import ConversationId, ConversationState
from engine.domain.facts import Fact
from engine.domain.ids import IdGenerator
from engine.domain.placement import PLACED_KEY, PlacedAnswer, placed_answers, without_engine_keys
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.graph.analysis.question_map import WorkflowMap, question_key
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.port import (
    AlreadyOpen,
    CancelResult,
    GraphRuntime,
    Started,
    StartRequest,
)

DEFAULT_PRIORITY = 3
MAX_OBJECTIVES = 20
"""Objectives read per lookup (a conversation's recent ones, a customer's of one intent)."""
MAX_RUNS = 200
"""Runs read per lookup, newest first, across the objectives being read."""
RECENT_TURNS = 20
"""Turns read to find when this conversation's previous batch was handled (replay)."""
NO_INPUTS: Mapping[str, Fact] = MappingProxyType({})
VISIT_PAGE = 200
"""Visits read per page of an earlier objective's runs (placed answers carried)."""

log = get_logger(__name__)


def _no_map(_: str) -> WorkflowMap | None:
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class Objective:
    id: CaseId
    intent: str | None
    details: Mapping[str, JsonValue]
    status: CaseStatus
    customer_ref: str | None
    opened_at: datetime
    live_run: TraversalId | None
    """At most one: one active objective, and one open run per workflow per objective (15b)."""
    last_run: TraversalId | None
    """The newest run, live or ended."""
    last_run_status: TraversalStatus | None
    last_run_ended_at: datetime | None
    """`completed_at` of the newest run when it has ended (any terminal status)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ObjectiveSet:
    """What the reading and the rules see each turn."""

    active: Objective | None
    paused: tuple[Objective, ...]
    queued: tuple[Objective, ...]
    recent: tuple[Objective, ...]
    """This conversation's objectives off the agenda whose last run is `COMPLETED` or `FAILED`
    and ended within the repeat window."""
    background: Objective | None = None
    """The objective whose run walks beside the active one, question held."""


@dataclass(frozen=True, slots=True, kw_only=True)
class RepeatMatch:
    """An open objective of the requested intent (a repeat is confirmed before it is
    continued)."""

    objective: Objective


class Objectives(Protocol):
    async def load(
        self,
        state: ConversationState,
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> ObjectiveSet: ...

    async def record(
        self,
        intent: str,
        details: Mapping[str, JsonValue],
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        turn: TurnId,
    ) -> Objective:
        """Open the objective's row and link the conversation (committed). A replayed batch
        adopts the objective its earlier attempt opened instead of opening a second one."""
        ...

    async def find_repeat(
        self,
        intent: str,
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
        graph_id: str | None = None,
    ) -> RepeatMatch | None:
        """`graph_id`: the intent's root graph, so a customer's legacy objective (recorded
        before objectives had an intent) whose open run is that graph is matched too."""
        ...

    async def amend(self, objective: CaseId, values: Mapping[str, JsonValue]) -> Objective: ...

    async def place(self, objective: CaseId, answers: Sequence[PlacedAnswer]) -> None:
        """Keep placed answers on the objective; a newer one for the same
        question replaces the older."""
        ...

    async def start(
        self,
        objective: CaseId,
        graph: str,
        *,
        turn: Turn,
        conversation_id: ConversationId,
        inputs: Mapping[str, Fact] = NO_INPUTS,
        carry: CarryScope | None = None,
    ) -> Started | AlreadyOpen:
        """`carry`: keep the placed answers of an ended earlier objective of the same intent
        on this one first; None: carry nothing (another one of a kind)."""
        ...

    async def stop(self, objective: CaseId, *, reason: str) -> CancelResult | None: ...

    async def related_run(
        self,
        objective: CaseId,
        *,
        refers_to: CaseId | None,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> TraversalId | None: ...


class ObjectiveBook:
    """Implements `Objectives`."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        runtime: GraphRuntime,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        repeat_window: timedelta,
        maps: Callable[[str], WorkflowMap | None] = _no_map,
    ) -> None:
        self._uow_factory = uow_factory
        self._runtime = runtime
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._repeat_window = repeat_window
        self._maps = maps
        """The workflow map of a root graph (`id@version`): which questions may be carried."""

    async def load(
        self,
        state: ConversationState,
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> ObjectiveSet:
        """The agenda's objectives and this conversation's recently ended ones. The set is
        the conversation's own; `customer_ref` scopes nothing here yet."""
        agenda = state.objectives
        since = now - self._repeat_window
        async with self._uow_factory() as uow:
            cases: dict[CaseId, Case] = {}
            for case_id in (agenda.active, agenda.background, *agenda.paused, *agenda.queued):
                if case_id is not None and CaseId(case_id) not in cases:
                    case = await uow.cases.get(CaseId(case_id))
                    if case is not None:
                        cases[case.case_id] = case
            listed = await uow.cases.list_for_conversation(
                conversation_id, opened_since=since, limit=MAX_OBJECTIVES
            )
            for case in listed:
                cases.setdefault(case.case_id, case)
            objectives = await _objectives(uow, cases.values())
        on_agenda = {agenda.active, agenda.background, *agenda.paused, *agenda.queued}

        def pick(ids: Iterable[UUID]) -> tuple[Objective, ...]:
            return tuple(objectives[CaseId(i)] for i in ids if CaseId(i) in objectives)

        recent = tuple(
            o
            for o in (objectives[c.case_id] for c in listed)
            if o.id not in on_agenda
            and o.last_run_status in (TraversalStatus.COMPLETED, TraversalStatus.FAILED)
            and o.last_run_ended_at is not None
            and o.last_run_ended_at >= since
        )
        active = pick([agenda.active] if agenda.active is not None else [])
        background = pick([agenda.background] if agenda.background is not None else [])
        return ObjectiveSet(
            active=active[0] if active else None,
            paused=pick(agenda.paused),
            queued=pick(agenda.queued),
            recent=recent,
            background=background[0] if background else None,
        )

    async def record(
        self,
        intent: str,
        details: Mapping[str, JsonValue],
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        turn: TurnId,
    ) -> Objective:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            adopted = await self._replayed(uow, intent, conversation_id, turn)
            if adopted is not None:
                return (await _objectives(uow, [adopted]))[adopted.case_id]
            case = Case(
                case_id=CaseId(self._ids.new()),
                tenant_id=self._tenant_id,
                status=CaseStatus.OPEN,
                owner=CaseOwner.AUTOMATION,
                priority=DEFAULT_PRIORITY,
                version=1,
                opened_at=now,
                customer_ref=customer_ref,
                intent=intent,
                details=dict(details),
            )
            await uow.cases.open(case)
            await uow.cases.link_conversation(
                case.case_id, conversation_id, tenant_id=self._tenant_id, now=now
            )
            await uow.commit()
        return _objective(case, [])

    async def find_repeat(
        self,
        intent: str,
        *,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
        graph_id: str | None = None,
    ) -> RepeatMatch | None:
        """An objective with this intent that is open (live run, or no run yet): first this
        conversation's (for the same customer, or untagged ones), then the customer's on any
        conversation. A finished objective is not a repeat: asking for it again is a new
        request; a `FAILED` one is a retry."""
        since = now - self._repeat_window
        async with self._uow_factory() as uow:
            mine = await uow.cases.list_for_conversation(
                conversation_id, opened_since=since, limit=MAX_OBJECTIVES
            )
            candidates = [
                c for c in mine if c.intent == intent and c.customer_ref in (None, customer_ref)
            ]
            if customer_ref is not None:
                theirs = await uow.cases.find_active_for_customer_intent(
                    self._tenant_id, customer_ref, intent, limit=MAX_OBJECTIVES
                )
                known = {c.case_id for c in candidates}
                candidates += [c for c in theirs if c.case_id not in known]
                if graph_id is not None:
                    candidates += await self._legacy(uow, customer_ref, graph_id, known)
            objectives = await _objectives(uow, candidates)
        ordered = [objectives[c.case_id] for c in candidates]
        for objective in ordered:
            if objective.status in ACTIVE_CASE_STATUSES and (
                objective.live_run is not None or objective.last_run is None
            ):
                return RepeatMatch(objective=objective)
        return None

    async def _legacy(
        self, uow: UnitOfWork, customer_ref: str, graph_id: str, known: set[CaseId]
    ) -> list[Case]:
        """The customer's open cases without an intent whose open run is
        `graph_id` (written before objectives)."""
        untagged = [
            c
            for c in await uow.cases.find_active_for_customer(
                self._tenant_id, customer_ref, limit=MAX_OBJECTIVES
            )
            if c.intent is None and c.case_id not in known
        ]
        if not untagged:
            return []
        runs = await uow.traversals.list_open_for_cases(
            [c.case_id for c in untagged], limit=MAX_RUNS
        )
        serving = {r.case_id for r in runs if r.graph_id == graph_id}
        return [c for c in untagged if c.case_id in serving]

    async def amend(self, objective: CaseId, values: Mapping[str, JsonValue]) -> Objective:
        """Merge `values` into the objective's details (CAS; on a concurrent change it reloads
        and re-applies once)."""
        try:
            return await self._amend_once(objective, values)
        except ConcurrencyConflict:
            return await self._amend_once(objective, values)

    async def place(self, objective: CaseId, answers: Sequence[PlacedAnswer]) -> None:
        if not answers:
            return
        try:
            await self._place_once(objective, answers)
        except ConcurrencyConflict:
            await self._place_once(objective, answers)

    async def _place_once(self, objective: CaseId, answers: Sequence[PlacedAnswer]) -> None:
        async with self._uow_factory() as uow:
            case = await uow.cases.get(objective)
            if case is None:
                raise NotFound(f"objective {objective} does not exist")
            stored = case.details.get(PLACED_KEY)
            placed: dict[str, JsonValue] = dict(stored) if isinstance(stored, dict) else {}
            placed.update({a.key: a.as_json() for a in answers})
            await uow.cases.set_details(
                objective,
                details={**case.details, PLACED_KEY: placed},
                expected_version=case.version,
            )
            await uow.commit()

    async def _amend_once(self, objective: CaseId, values: Mapping[str, JsonValue]) -> Objective:
        async with self._uow_factory() as uow:
            case = await uow.cases.get(objective)
            if case is None:
                raise NotFound(f"objective {objective} does not exist")
            updated = await uow.cases.set_details(
                objective, details={**case.details, **values}, expected_version=case.version
            )
            amended = (await _objectives(uow, [updated]))[objective]
            await uow.commit()
        return amended

    async def start(
        self,
        objective: CaseId,
        graph: str,
        *,
        turn: Turn,
        conversation_id: ConversationId,
        inputs: Mapping[str, Fact] = NO_INPUTS,
        carry: CarryScope | None = None,
    ) -> Started | AlreadyOpen:
        """Start `graph` for the objective. A replayed batch gets the outcome its first
        attempt saved for this turn, even when that run has since ended; an
        objective with a live run gets `AlreadyOpen` for it and nothing starts (one live run
        per objective). With `carry`, the placed answers of an ended earlier
        objective of the same intent are kept on this one before the run starts."""
        async with self._uow_factory() as uow:
            runs = await uow.traversals.list_for_cases([objective], limit=MAX_RUNS)
            for run in runs:
                saved = await uow.turn_results.get(run.id, turn.id)
                if saved is not None:
                    return Started(run.id, saved.outcome)
        live = next((run for run in runs if not run.status.is_terminal), None)
        if live is not None:
            return AlreadyOpen(live.id, live.status)
        if carry is not None:
            try:
                await self._carry(objective, graph, conversation_id, carry)
            except ConcurrencyConflict:
                await self._carry(objective, graph, conversation_id, carry)
        return await self._runtime.start_traversal(
            StartRequest(
                graph=graph,
                case_id=objective,
                inputs=inputs,
                turn=turn,
                origin_conversation_id=conversation_id,
            )
        )

    async def _carry(
        self,
        objective: CaseId,
        graph: str,
        conversation_id: ConversationId,
        carry: CarryScope,
    ) -> None:
        """Keep on `objective` the placed answers of the newest
        earlier objective of its intent in this conversation, when it has ended, for the
        questions no run of that objective reached. One unit of work; a concurrent change to
        `objective` raises `ConcurrencyConflict` (the caller tries once more)."""
        workflow = self._maps(graph)
        if workflow is None:
            return
        keys = frozenset(q.key for q in (*workflow.questions, *workflow.values))
        now = self._clock.now()
        async with self._uow_factory() as uow:
            target = await uow.cases.get(objective)
            if target is None or target.intent is None:
                return
            source = await self._earlier(uow, target, conversation_id, now, carry)
            if source is None:
                return
            stored = target.details.get(PLACED_KEY)
            held: dict[str, JsonValue] = dict(stored) if isinstance(stored, dict) else {}
            answers = carried(
                source,
                reached=await _reached(uow, source.id),
                keys=keys,
                held=frozenset(held),
                confirmed=carry.confirmed,
                now=now,
            )
            if not answers:
                return
            held.update({a.key: a.as_json() for a in answers})
            await uow.cases.set_details(
                objective,
                details={**target.details, PLACED_KEY: held},
                expected_version=target.version,
            )
            await uow.commit()
        log.info(
            "placement.carried",
            objective=str(objective),
            source=str(source.id),
            graph=graph,
            carried=[a.key for a in answers],
        )

    async def _earlier(
        self,
        uow: UnitOfWork,
        target: Case,
        conversation_id: ConversationId,
        now: datetime,
        carry: CarryScope,
    ) -> EarlierObjective | None:
        """The objective `target` may carry placed answers from (`placed_carry.source_of`):
        the newest of this conversation's objectives of its intent opened before it within the
        repeat window, when it has no live run, whatever it holds (an earlier one is never read
        past it: what it used or never took is not carried again). Each answer's own age is
        checked by `carried`."""
        listed = await uow.cases.list_for_conversation(
            conversation_id, opened_since=now - self._repeat_window, limit=MAX_OBJECTIVES
        )
        same = [
            c
            for c in listed
            if c.case_id != target.case_id
            and c.intent == target.intent
            and c.opened_at <= target.opened_at
        ]
        if not same:
            return None
        runs = await uow.traversals.list_for_cases([c.case_id for c in same], limit=MAX_RUNS)
        live = {r.case_id for r in runs if not r.status.is_terminal}
        return source_of(
            [
                EarlierObjective(
                    id=c.case_id,
                    account=c.customer_ref,
                    opened_at=c.opened_at,
                    placed=placed_answers(c.details),
                    live=c.case_id in live,
                )
                for c in same
            ],
            carry.confirmed,
        )

    async def stop(self, objective: CaseId, *, reason: str) -> CancelResult | None:
        """Cancel the objective's live run; None when it has none."""
        async with self._uow_factory() as uow:
            runs = await uow.traversals.list_for_cases([objective], limit=MAX_RUNS)
        live = next((run for run in runs if not run.status.is_terminal), None)
        if live is None:
            return None
        return await self._runtime.cancel(live.id, reason)

    async def related_run(
        self,
        objective: CaseId,
        *,
        refers_to: CaseId | None,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> TraversalId | None:
        """The finished run the start of `objective` may read offers from.

        With `refers_to` naming another objective of this conversation, only that objective
        counts: its last run, when it `COMPLETED` within the repeat window; otherwise none (the
        customer pointed at it, so no other run stands in). Without one, the newest run among
        this conversation's other objectives opened and `COMPLETED` within the window. A run
        of `objective` itself never offers to it: `refers_to` naming `objective` (starting a
        queued objective, or a retry) counts as no `refers_to`, so the fallback applies.

        Isolation: only an objective tagged with `customer_ref` (the confirmed
        account) or with no account is read; with nobody confirmed, only an untagged one.
        Another customer's run is never related, referred to or not."""
        if refers_to == objective:
            refers_to = None
        since = now - self._repeat_window
        referred_to = refers_to
        allowed = {None, customer_ref}
        async with self._uow_factory() as uow:
            if referred_to is not None:
                linked = await uow.cases.list_conversations(referred_to, limit=MAX_OBJECTIVES)
                referred = await uow.cases.get(referred_to)
                if (
                    conversation_id not in linked
                    or referred is None
                    or referred.customer_ref not in allowed
                ):
                    return None
                cases = [referred_to]
            else:
                mine = await uow.cases.list_for_conversation(
                    conversation_id, opened_since=since, limit=MAX_OBJECTIVES
                )
                cases = [
                    c.case_id for c in mine if c.case_id != objective and c.customer_ref in allowed
                ]
            runs = await uow.traversals.list_for_cases(cases, limit=MAX_RUNS)
        if referred_to is not None:
            runs = runs[:1]  # newest first: only the referred objective's last run
        completed = [
            run
            for run in runs
            if run.status is TraversalStatus.COMPLETED
            and run.completed_at is not None
            and run.completed_at >= since
        ]
        newest = max(completed, key=lambda run: (run.completed_at, run.id), default=None)
        return newest.id if newest is not None else None

    async def _replayed(
        self, uow: UnitOfWork, intent: str, conversation_id: ConversationId, turn: TurnId
    ) -> Case | None:
        """The objective an earlier attempt of this batch opened (a crash before the state was
        saved): one of this conversation, with this intent, opened since the batch's first
        message arrived, whose run was started by that message (its `active_turn` or saved
        turn result), or that has no run and was opened after the previous batch was handled.
        Under the conversation lease only that attempt can have done either."""
        arrived = await uow.turns.get(turn)
        if arrived is None:
            return None
        opened = [
            c
            for c in await uow.cases.list_for_conversation(
                conversation_id, opened_since=arrived.created_at, limit=MAX_OBJECTIVES
            )
            if c.intent == intent
        ]
        if not opened:
            return None
        runs: dict[CaseId, list[Traversal]] = defaultdict(list)
        for run in await uow.traversals.list_for_cases([c.case_id for c in opened], limit=MAX_RUNS):
            runs[run.case_id].append(run)
        handled = [
            t.processed_at
            for t in await uow.turns.recent(conversation_id, limit=RECENT_TURNS)
            if t.processed_at is not None
        ]
        for case in opened:
            if not runs[case.case_id]:
                if all(case.opened_at > at for at in handled):
                    return case
                continue
            for run in runs[case.case_id]:
                if (run.active_turn is not None and run.active_turn.id == turn) or (
                    await uow.turn_results.get(run.id, turn) is not None
                ):
                    return case
        return None


async def _reached(uow: UnitOfWork, objective: CaseId) -> frozenset[str]:
    """The question keys (`<graph id>/<node id>`) any run of `objective` visited."""
    reached: set[str] = set()
    for run in await uow.traversals.list_for_cases([objective], limit=MAX_RUNS):
        cursor = None
        while True:
            page = await uow.node_visits.list_for_traversal(run.id, limit=VISIT_PAGE, after=cursor)
            reached.update(question_key(v.graph_id, v.node_id) for v in page.items)
            cursor = page.next_cursor
            if cursor is None:
                break
    return frozenset(reached)


async def _objectives(uow: UnitOfWork, cases: Iterable[Case]) -> dict[CaseId, Objective]:
    by_id = {case.case_id: case for case in cases}
    if not by_id:
        return {}
    runs: dict[CaseId, list[Traversal]] = defaultdict(list)
    for run in await uow.traversals.list_for_cases(list(by_id), limit=MAX_RUNS):
        runs[run.case_id].append(run)
    return {case_id: _objective(case, runs[case_id]) for case_id, case in by_id.items()}


def _objective(case: Case, runs: Sequence[Traversal]) -> Objective:
    """`runs` newest first."""
    live = next((run for run in runs if not run.status.is_terminal), None)
    last = runs[0] if runs else None
    return Objective(
        id=case.case_id,
        intent=case.intent,
        details=without_engine_keys(case.details),
        status=case.status,
        customer_ref=case.customer_ref,
        opened_at=case.opened_at,
        live_run=live.id if live is not None else None,
        last_run=last.id if last is not None else None,
        last_run_status=last.status if last is not None else None,
        last_run_ended_at=last.completed_at if last is not None else None,
    )
