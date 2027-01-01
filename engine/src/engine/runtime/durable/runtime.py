"""`DurableGraphRuntime`: the `GraphRuntime` over repository ports.

No SQL here: Postgres specifics (lease SQL, `SKIP LOCKED`, `NOTIFY`) live in the repositories
and the `WakeupNotifier`. One writer per traversal: every wake first takes the traversal's
lease; every checkpoint is fenced by lease owner and version.
"""

import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta

from engine.domain.clock import Clock
from engine.domain.errors import WriteInFlight
from engine.domain.ids import IdGenerator
from engine.domain.outcome import Completed, TraversalOutcome
from engine.domain.signal import Signal, StoredSignal
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn
from engine.domain.visit import NodeVisit
from engine.graph.compiled import CompiledGraph
from engine.graph.registry import UnknownGraph
from engine.observability.logging import get_logger
from engine.observability.trace_ids import trace_scope
from engine.observability.tracing import NoOpTracer, Tracer
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.ports.results import Existing
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.durable.starting import new_traversal, publish_graph_tree
from engine.runtime.durable.views import traversal_view
from engine.runtime.durable.wake_loop import WakeLoop, WakeWatch
from engine.runtime.durable.wake_trace import WakeTrace
from engine.runtime.graphs import GraphRefresher, GraphSource
from engine.runtime.jumps import (
    Landing,
    VisitedMenu,
    pending_question,
    previous_question,
    visited_menus,
)
from engine.runtime.port import (
    PENDING_QUESTION,
    PREVIOUS_QUESTION,
    AlreadyEnded,
    AlreadyOpen,
    Cancelled,
    CancelResult,
    HumanRequestNotAllowed,
    JumpRefused,
    OutcomeEvent,
    OutcomeListener,
    SignalAccepted,
    Started,
    StartRequest,
    StartResult,
    TraversalBusy,
    TraversalNotFound,
    TraversalView,
    WakeTrigger,
)
from engine.runtime.services import WakeContext
from engine.runtime.walker import Walker

log = get_logger(__name__)

_BUSY_RETRY_S = 0.05
_VISIT_PAGE = 500


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeConfig:
    tenant_id: str
    owner: str
    lease_ttl: timedelta
    busy_wait: timedelta
    max_wake_failures: int = 3


class DurableGraphRuntime:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        graphs: GraphSource,
        walker: Walker,
        loop: WakeLoop,
        notifier: WakeupNotifier,
        listener: OutcomeListener,
        clock: Clock,
        ids: IdGenerator,
        config: RuntimeConfig,
        refresher: GraphRefresher | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        """`refresher` reloads this process's graphs once when a start names a version it
        has not loaded yet (the wake loop does the same for traversals it advances).
        `tracer` opens one root span per wake that has work (default: none)."""
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._traced = not isinstance(self._tracer, NoOpTracer)
        self._refresher = refresher
        self._uow_factory = uow_factory
        self._graphs = graphs
        self._walker = walker
        self._loop = loop
        self._notifier = notifier
        self._listener = listener
        self._clock = clock
        self._ids = ids
        self._config = config

    # --- GraphRuntime ----------------------------------------------------------------------

    async def start_traversal(self, request: StartRequest) -> StartResult:
        graph = await self._require(request.graph)
        now = self._clock.now()
        traversal = new_traversal(
            graph,
            request,
            traversal_id=TraversalId(self._ids.new()),
            now=now,
            tenant_id=self._config.tenant_id,
            owner=self._lease_token(),
            lease_until=now + self._config.lease_ttl,
        )
        async with self._uow_factory() as uow:
            await publish_graph_tree(
                uow,
                self._graphs,
                graph,
                tenant_id=self._config.tenant_id,
                now=now,
                published_by=self._config.owner,
            )
            created = await uow.traversals.create(traversal)
            if isinstance(created, Existing):
                existing = created.value
                saved = (
                    await uow.turn_results.get(existing.id, request.turn.id)
                    if request.turn is not None
                    else None
                )
                if saved is not None:
                    return Started(existing.id, saved.outcome)
                return AlreadyOpen(existing.id, existing.status)
            await uow.commit()
        log.info("traversal.started", traversal_id=str(traversal.id), graph=request.graph)
        wake = WakeContext(trigger=WakeTrigger.START, started_at=now, turn=request.turn)
        _, outcome = await self._walk(created.value, wake)
        return Started(traversal.id, outcome)

    async def deliver_turn(self, traversal_id: TraversalId, turn: Turn) -> TraversalOutcome:
        try:
            return await self._deliver_turn(traversal_id, turn)
        except LeaseLost as error:
            raise TraversalBusy(f"traversal {traversal_id} was taken over mid-walk") from error
        except WriteInFlight as error:
            raise TraversalBusy(f"traversal {traversal_id} has a write in flight") from error

    async def _deliver_turn(self, traversal_id: TraversalId, turn: Turn) -> TraversalOutcome:
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            return saved
        traversal = await self._acquire_waiting(traversal_id)
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            await self._release(traversal)
            return saved
        active = traversal.active_turn
        consumed = active is not None and active.id == turn.id
        if not consumed and (active is not None or traversal.status is TraversalStatus.RUNNING):
            # An earlier wake stopped mid-walk (a crash): finish it first, saving the outcome
            # of the turn it was consuming, so this turn meets the traversal at its pause.
            traversal = await self._recover_under_lease(traversal)
        wake = WakeContext(trigger=WakeTrigger.TURN, started_at=self._clock.now(), turn=turn)
        _, outcome = await self._walk(
            traversal,
            wake,
            answer=None if consumed else turn,
            detour=not consumed and traversal.status.is_waiting,
        )
        return outcome

    async def request_human(
        self, traversal_id: TraversalId, turn: Turn
    ) -> TraversalOutcome | HumanRequestNotAllowed:
        try:
            return await self._request_human(traversal_id, turn)
        except LeaseLost as error:
            raise TraversalBusy(f"traversal {traversal_id} was taken over mid-walk") from error
        except WriteInFlight as error:
            raise TraversalBusy(f"traversal {traversal_id} has a write in flight") from error

    async def _request_human(
        self, traversal_id: TraversalId, turn: Turn
    ) -> TraversalOutcome | HumanRequestNotAllowed:
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            return saved
        async with self._uow_factory() as uow:
            stored = await uow.traversals.get(traversal_id)
        if stored is None:
            raise TraversalNotFound(f"traversal {traversal_id} does not exist")
        root = await self._require(f"{stored.graph_id}@{stored.graph_version}")
        if root.on_human_request is None:
            return HumanRequestNotAllowed(traversal_id)
        traversal = await self._acquire_waiting(traversal_id)
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            await self._release(traversal)
            return saved
        active = traversal.active_turn
        consumed = active is not None and active.id == turn.id
        if not consumed and (active is not None or traversal.status is TraversalStatus.RUNNING):
            # As `deliver_turn`: finish an interrupted wake before moving the traversal.
            traversal = await self._recover_under_lease(traversal)
        wake = WakeContext(trigger=WakeTrigger.TURN, started_at=self._clock.now(), turn=turn)
        _, outcome = await self._walk(traversal, wake, human=not consumed)
        return outcome

    async def menus(self, traversal_id: TraversalId) -> tuple[VisitedMenu, ...]:
        async with self._uow_factory() as uow:
            traversal = await uow.traversals.get(traversal_id)
            if traversal is None or traversal.status is not TraversalStatus.AWAITING_INPUT:
                return ()
            visits = await self._visits(uow, traversal_id)
        return visited_menus(traversal.frames, visits)

    async def jump(
        self, traversal_id: TraversalId, turn: Turn, menu: str
    ) -> TraversalOutcome | JumpRefused:
        try:
            return await self._jump(traversal_id, turn, menu)
        except LeaseLost as error:
            raise TraversalBusy(f"traversal {traversal_id} was taken over mid-walk") from error
        except WriteInFlight as error:
            raise TraversalBusy(f"traversal {traversal_id} has a write in flight") from error

    async def _jump(
        self, traversal_id: TraversalId, turn: Turn, menu: str
    ) -> TraversalOutcome | JumpRefused:
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            return saved
        traversal = await self._acquire_waiting(traversal_id)
        saved = await self._saved_outcome(traversal_id, turn)
        if saved is not None:
            await self._release(traversal)
            return saved
        target: VisitedMenu | None = None
        if traversal.status is TraversalStatus.AWAITING_INPUT and traversal.active_turn is None:
            async with self._uow_factory() as uow:
                visits = await self._visits(uow, traversal_id)
            if menu == PREVIOUS_QUESTION:
                target = previous_question(traversal.frames, visits)
            elif menu == PENDING_QUESTION:
                target = pending_question(traversal.frames, visits)
            else:
                found = visited_menus(traversal.frames, visits)
                target = next((m for m in found if m.key == menu), None)
        if target is None:
            await self._release(traversal)
            return JumpRefused(traversal_id)
        wake = WakeContext(trigger=WakeTrigger.TURN, started_at=self._clock.now(), turn=turn)
        _, outcome = await self._walk(traversal, wake, jump=target.landing)
        return outcome

    @staticmethod
    async def _visits(uow: UnitOfWork, traversal_id: TraversalId) -> list[NodeVisit]:
        visits: list[NodeVisit] = []
        cursor = None
        while True:
            page = await uow.node_visits.list_for_traversal(
                traversal_id, limit=_VISIT_PAGE, after=cursor
            )
            visits.extend(page.items)
            cursor = page.next_cursor
            if cursor is None:
                return visits

    async def signal(self, traversal_id: TraversalId, signal: Signal) -> SignalAccepted:
        stored = StoredSignal(
            signal_id=self._ids.new(),
            tenant_id=self._config.tenant_id,
            traversal_id=traversal_id,
            signal=signal,
            received_at=self._clock.now(),
        )
        async with self._uow_factory() as uow:
            if await uow.traversals.get(traversal_id) is None:
                raise TraversalNotFound(f"traversal {traversal_id} does not exist")
            result = await uow.signals.store(stored)
            await uow.commit()
        duplicate = isinstance(result, Existing)
        if not duplicate:
            await self._notifier.notify(traversal_id)
            await self.wake(traversal_id, WakeTrigger.SIGNAL)
        return SignalAccepted(result.value.signal_id, duplicate=duplicate)

    async def cancel(self, traversal_id: TraversalId, reason: str) -> CancelResult:
        try:
            return await self._cancel(traversal_id, reason)
        except LeaseLost as error:
            raise TraversalBusy(f"traversal {traversal_id} was taken over") from error

    async def _cancel(self, traversal_id: TraversalId, reason: str) -> CancelResult:
        traversal = await self._acquire_waiting(traversal_id)
        if traversal.status.is_terminal:
            await self._release(traversal)
            return AlreadyEnded(traversal_id, traversal.status)
        now = self._clock.now()
        ended = replace(
            traversal,
            status=TraversalStatus.CANCELLED,
            wait=None,
            prompt=None,
            active_turn=None,
            completed_at=now,
            updated_at=now,
        )
        async with self._uow_factory() as uow:
            saved = await uow.traversals.save_checkpoint(
                ended,
                expected_version=traversal.version,
                owner=_held(traversal),
                lease_until=now + self._config.lease_ttl,
            )
            if traversal.wait is not None:
                await uow.waits.close(traversal_id)
                await uow.human_tasks.cancel_active(traversal_id, now=now)
            await uow.timers.cancel_all(traversal_id, now=now)
            event = OutcomeEvent(
                traversal_id=traversal_id,
                case_id=traversal.case_id,
                trigger=WakeTrigger.CANCEL,
                outcome=Completed(status="CANCELLED", reason=reason),
            )
            await self._listener.on_outcome(uow, event)
            await uow.traversals.release_lease(
                traversal_id, owner=_held(traversal), expected_version=saved.version
            )
            await uow.commit()
        log.info("traversal.cancelled", traversal_id=str(traversal_id), reason=reason)
        return Cancelled(traversal_id)

    async def get(self, traversal_id: TraversalId) -> TraversalView | None:
        async with self._uow_factory() as uow:
            traversal = await uow.traversals.get(traversal_id)
        return traversal_view(traversal) if traversal is not None else None

    # --- worker entry points ---------------------------------------------------------------

    async def wake(
        self, traversal_id: TraversalId, trigger: WakeTrigger
    ) -> TraversalOutcome | None:
        """Advance a traversal if its lease is free (signals, timers, recovery). Returns the
        wake's outcome, or None if another worker holds the lease (it will see the change)."""
        traversal = await self._try_acquire(traversal_id)
        if traversal is None:
            return None
        wake = WakeContext(
            trigger=trigger, started_at=self._clock.now(), turn=traversal.active_turn
        )
        scope = trace_scope(
            conversation_id=traversal.origin_conversation_id, traversal_id=traversal.id
        )
        if not self._traced:
            with scope:
                _, outcome = await self._walk(traversal, wake)
                return outcome
        # The span opens when the wake first has work: a wake that visits nothing leaves none.
        with scope, WakeTrace(self._tracer, traversal, trigger) as watch:
            after, outcome = await self._walk(traversal, wake, watch=watch)
            watch.finish(outcome, visits=after.last_visit_seq - traversal.last_visit_seq)
            return outcome

    async def _walk(
        self,
        traversal: Traversal,
        wake: WakeContext,
        *,
        answer: Turn | None = None,
        detour: bool = False,
        human: bool = False,
        jump: Landing | None = None,
        watch: WakeWatch | None = None,
    ) -> tuple[Traversal, TraversalOutcome]:
        """Run one wake; count it if it raises. At `max_wake_failures` consecutive
        failed wakes the traversal fails instead of being retried again. Not faults of the
        traversal, so not counted: a lost lease, a busy traversal (graphs not loaded yet), and
        a write still in flight."""
        try:
            return await self._loop.run(
                traversal,
                wake,
                answer=answer,
                detour=detour,
                human=human,
                jump=jump,
                watch=watch,
            )
        except (LeaseLost, TraversalBusy, WriteInFlight):
            raise
        except Exception as error:
            ended = await self._count_failed_wake(traversal, wake)
            if ended is None:
                raise
            log.error(
                "wake.failed_repeatedly",
                traversal_id=str(traversal.id),
                error=type(error).__name__,
                max_wake_failures=self._config.max_wake_failures,
            )
            return ended

    async def _count_failed_wake(
        self, traversal: Traversal, wake: WakeContext
    ) -> tuple[Traversal, TraversalOutcome] | None:
        """Record the failed wake; if it reached the limit, fail the traversal. None when the
        wake may simply be retried (or the failure could not be recorded)."""
        owner = _held(traversal)
        try:
            async with self._uow_factory() as uow:
                failures = await uow.traversals.record_wake_failure(traversal.id, owner=owner)
                await uow.commit()
            log.warning("wake.failure_counted", traversal_id=str(traversal.id), failures=failures)
            if failures < self._config.max_wake_failures:
                return None
            return await self._loop.fail_repeatedly(traversal.id, owner, wake)
        except Exception:
            # The original failure is what the caller sees; this one must not mask it.
            log.exception("wake.failure_not_recorded", traversal_id=str(traversal.id))
            return None

    async def _require(self, ref: str) -> CompiledGraph:
        """The graph `ref`, refreshing this process's graphs once if it is not loaded yet;
        raises `UnknownGraph` if the database does not have it either."""
        graph = self._graphs.get(ref)
        if graph is not None:
            return graph
        if self._refresher is None:
            raise UnknownGraph(f"graph {ref} is not registered")
        log.warning("graph.require.miss", graph=ref, refreshing=True)
        await self._refresher.refresh()
        return self._graphs.require(ref)

    # --- leases ----------------------------------------------------------------------------

    def _lease_token(self) -> str:
        """A lease owner unique to one wake: two coroutines of one process never hold the
        same traversal's lease at once."""
        return f"{self._config.owner}:{self._ids.new().hex[-12:]}"

    async def _try_acquire(self, traversal_id: TraversalId) -> Traversal | None:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            try:
                traversal = await uow.traversals.acquire_lease(
                    traversal_id,
                    owner=self._lease_token(),
                    until=now + self._config.lease_ttl,
                    now=now,
                )
            except NotFound as error:
                raise TraversalNotFound(f"traversal {traversal_id} does not exist") from error
            await uow.commit()
        return traversal

    async def _acquire_waiting(self, traversal_id: TraversalId) -> Traversal:
        """Take the lease, waiting up to `busy_wait` for another holder to finish."""
        attempts = max(1, int(self._config.busy_wait.total_seconds() / _BUSY_RETRY_S))
        for attempt in range(attempts):
            traversal = await self._try_acquire(traversal_id)
            if traversal is not None:
                return traversal
            if attempt + 1 < attempts:
                await asyncio.sleep(_BUSY_RETRY_S)
        raise TraversalBusy(f"traversal {traversal_id} is being advanced by another worker")

    async def _release(self, traversal: Traversal) -> None:
        async with self._uow_factory() as uow:
            await uow.traversals.release_lease(
                traversal.id, owner=_held(traversal), expected_version=traversal.version
            )
            await uow.commit()

    async def _recover_under_lease(self, traversal: Traversal) -> Traversal:
        wake = WakeContext(
            trigger=WakeTrigger.RECOVERY, started_at=self._clock.now(), turn=traversal.active_turn
        )
        await self._walk(traversal, wake)
        return await self._acquire_waiting(traversal.id)

    async def _saved_outcome(
        self, traversal_id: TraversalId, turn: Turn
    ) -> TraversalOutcome | None:
        async with self._uow_factory() as uow:
            saved = await uow.turn_results.get(traversal_id, turn.id)
        return saved.outcome if saved is not None else None


def _held(traversal: Traversal) -> str:
    if traversal.lease_owner is None:
        raise ValueError(f"traversal {traversal.id} has no lease")
    return traversal.lease_owner
