"""Hypothesis state machine over the runtime: random interleavings of
turns, duplicate turns, signals (with duplicate keys), hints, time passing with timer firing,
and worker crashes mid-node, run by two workers that share one store.

Invariants checked after every checkpoint:
1. the visit log is contiguous: no visit recorded twice, none lost;
2. a turn delivered twice returns the same outcome;
3. a signal is consumed at most once and never lost (no matching signal pending while the
   traversal is paused and unleased);
4. status and waits agree: an open wait ⇒ `WAITING_*`, or a `turn`/hint detour from it;
   `WAITING_*` ⇒ an open wait; `AWAITING_INPUT` ⇒ one live expiry timer for the question;
5. a detour never closes or re-times its wait (same row for the same opened visit);
6. an answered question never expires; an unanswered one expires at most once.
"""

import asyncio
from collections.abc import Awaitable
from datetime import timedelta
from typing import ClassVar, Literal

from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from engine.bootstrap import Container, RuntimeBundle, build_container, build_runtime
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator, seeded_id_generator
from engine.domain.outcome import TraversalOutcome
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.visit import NodeVisit
from engine.domain.wait import TraversalWait
from engine.graph.registry import GraphRegistry
from engine.persistence.memory.store import MemoryStore
from engine.runtime.pauses import expiry_signal, wait_signal
from engine.runtime.port import Started, StartRequest, TraversalBusy
from tests.conftest import FROZEN_AT
from tests.graph_fixtures import load_registry
from tests.runtime.crash import SimulatedCrash
from tests.runtime.harness import FIXTURES, runtime_settings
from tests.runtime.machine_support import CrashSwitch, crash_switched_registry

GRAPHS: GraphRegistry = load_registry(FIXTURES / "machine")
ANSWERS = ("yes", "yes", "12", "12", "no", "abc", "hello")
EVENT_KEYS = ("cb:1", "cb:1", "cb:2")
DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=1),
    timedelta(minutes=31),
    timedelta(minutes=61),
    timedelta(hours=3),
)
LEASE_EXPIRY = timedelta(seconds=31)


class RuntimeMachine(RuleBasedStateMachine):
    database_url: ClassVar[str | None] = None

    def __init__(self) -> None:
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self.clock = FrozenClock(FROZEN_AT)
        self.ids: IdGenerator = seeded_id_generator(self.clock, seed=7)
        self.crash = CrashSwitch()
        self.store = MemoryStore()
        self.workers: list[tuple[Container, RuntimeBundle]] = [
            self._worker("worker-a"),
            self._worker("worker-b"),
        ]
        self.traversal_id: TraversalId | None = None
        self.turn_outcomes: dict[TurnId, tuple[TraversalId, Turn, TraversalOutcome]] = {}
        self.wait_rows: dict[tuple[TraversalId, int], TraversalWait] = {}
        self.ended = False

    # --- setup -------------------------------------------------------------------------------

    def _worker(self, owner: str) -> tuple[Container, RuntimeBundle]:
        backend: Literal["postgres", "memory"] = "postgres" if self.database_url else "memory"
        container = build_container(
            runtime_settings(database_url=self.database_url),
            clock=self.clock,
            ids=self.ids,
            persistence=backend,
            configure_logs=False,
            memory_store=self.store,
        )
        executors = crash_switched_registry(self.crash)
        return container, build_runtime(container, GRAPHS, executors=executors, owner=owner)

    def run[T](self, awaitable: Awaitable[T]) -> T:
        return self.loop.run_until_complete(awaitable)

    def teardown(self) -> None:
        for container, _ in self.workers:
            self.run(container.aclose())
        self.loop.close()

    def _bundle(self, worker: int) -> RuntimeBundle:
        return self.workers[worker][1]

    # --- rules -------------------------------------------------------------------------------

    @precondition(lambda self: self.traversal_id is None or self.ended)
    @rule()
    def start(self) -> None:
        """Start a traversal (again, for a new case, once the previous one ended)."""
        case = self.run(self._open_case())
        result = self.run(
            self._bundle(0).runtime.start_traversal(StartRequest(graph="machine@1", case_id=case))
        )
        assert isinstance(result, Started)
        self.traversal_id = result.traversal_id
        self.ended = False

    @precondition(lambda self: self.traversal_id is not None)
    @rule(text=st.sampled_from(ANSWERS), worker=st.integers(0, 1), crash=st.booleans())
    def deliver(self, text: str, worker: int, crash: bool) -> None:
        turn = Turn(id=TurnId(self.ids.new()), text=text)
        self._deliver(turn, worker, crash=crash)

    @precondition(lambda self: bool(self.turn_outcomes))
    @rule(data=st.data(), worker=st.integers(0, 1))
    def redeliver(self, data: st.DataObject, worker: int) -> None:
        turn_id = data.draw(st.sampled_from(sorted(self.turn_outcomes)))
        traversal_id, turn, outcome = self.turn_outcomes[turn_id]
        again = self._call(self._bundle(worker).runtime.deliver_turn(traversal_id, turn))
        if again is not None:
            assert again == outcome, "a turn delivered twice must return the same outcome"

    @precondition(lambda self: self.traversal_id is not None)
    @rule(key=st.sampled_from(EVENT_KEYS), hint=st.booleans(), crash=st.booleans())
    def send_signal(self, key: str, hint: bool, crash: bool) -> None:
        kind, source = (SignalKind.HINT, "nudge") if hint else (SignalKind.EVENT, "callback")
        signal = Signal(kind=kind, dedupe_key=f"{source}:{key}", source=source, payload={"k": key})
        self.crash.armed = crash
        self._call(self._bundle(0).runtime.signal(self._tid, signal))

    @precondition(lambda self: self.traversal_id is not None)
    @rule(delay=st.sampled_from(DELAYS), worker=st.integers(0, 1), crash=st.booleans())
    def pass_time(self, delay: timedelta, worker: int, crash: bool) -> None:
        self.clock.advance(delay)
        self.crash.armed = crash
        self._call(self._bundle(worker).sweepers.run_once())

    @precondition(lambda self: self.traversal_id is not None)
    @rule(worker=st.integers(0, 1))
    def restart_after_lease_expiry(self, worker: int) -> None:
        self.clock.advance(LEASE_EXPIRY)
        self._call(self._bundle(worker).sweepers.run_once())

    # --- invariants ----------------------------------------------------------------------------

    @invariant()
    def visit_log_is_contiguous(self) -> None:
        if self.traversal_id is None:
            return
        visits = self.run(self._visits())
        traversal = self.run(self._traversal())
        assert [v.visit_seq for v in visits] == list(range(1, len(visits) + 1))
        assert traversal.last_visit_seq == len(visits)

    @invariant()
    def status_and_waits_agree(self) -> None:
        if self.traversal_id is None:
            return
        traversal = self.run(self._traversal())
        self.ended = traversal.status.is_terminal
        row = self.run(self._open_wait())
        if row is not None:
            assert traversal.wait is not None, "an open wait row needs the traversal's copy"
            assert (row.node_id, row.deadline_at) == (
                traversal.wait.node_id,
                traversal.wait.deadline_at,
            )
            key = (traversal.id, traversal.wait.opened_visit_seq)
            seen = self.wait_rows.setdefault(key, row)
            assert seen == row, "a detour must not close or re-time its wait"
            if not traversal.status.is_waiting:
                assert traversal.status in (TraversalStatus.RUNNING, TraversalStatus.AWAITING_INPUT)
                left_by = self._last_exit(self.run(self._visits()), row.node_id)
                assert left_by is not None, "a wait is open but its node was never left"
                assert left_by == "turn" or left_by.startswith("hint."), (
                    f"the wait stayed open after leaving by '{left_by}' (not a detour)"
                )
        if traversal.status.is_waiting:
            assert row is not None
        if traversal.status is TraversalStatus.AWAITING_INPUT:
            assert traversal.prompt is not None
            timers = self.run(self._live_expiry_timers())
            assert [t.timer_id for t in timers] == [traversal.prompt.timer_id]

    @invariant()
    def no_signal_is_lost(self) -> None:
        if self.traversal_id is None:
            return
        traversal = self.run(self._traversal())
        if traversal.lease_owner is not None or traversal.status.is_terminal:
            return
        pending = self.run(self._pending())
        if traversal.status is TraversalStatus.AWAITING_INPUT:
            assert expiry_signal(traversal, pending) is None, "an expiry signal was left pending"
        if traversal.status.is_waiting:
            assert wait_signal(traversal, pending) is None, "a matching signal was left pending"

    @invariant()
    def questions_expire_only_unanswered_and_once(self) -> None:
        if self.traversal_id is None:
            return
        visits = self.run(self._visits())
        for index, visit in enumerate(visits):
            if visit.result.get("expired") or (
                visit.edge_label == "timeout" and visit.node_type in ("CONFIRM", "COLLECT")
            ):
                previous = visits[index - 1]
                assert previous.node_id == visit.node_id
                assert previous.status.value == "YIELDED", "only an unanswered question expires"

    # --- helpers -------------------------------------------------------------------------------

    @property
    def _tid(self) -> TraversalId:
        assert self.traversal_id is not None
        return self.traversal_id

    @staticmethod
    def _last_exit(visits: list[NodeVisit], node_id: str) -> str | None:
        exits = [v.edge_label for v in visits if v.node_id == node_id and v.edge_label]
        return exits[-1] if exits else None

    def _deliver(self, turn: Turn, worker: int, *, crash: bool) -> None:
        self.crash.armed = crash
        outcome = self._call(self._bundle(worker).runtime.deliver_turn(self._tid, turn))
        if outcome is not None:
            self.turn_outcomes[turn.id] = (self._tid, turn, outcome)

    def _call[T](self, awaitable: Awaitable[T]) -> T | None:
        try:
            return self.run(awaitable)
        except (SimulatedCrash, TraversalBusy):
            return None
        finally:
            self.crash.armed = False

    async def _open_case(self) -> CaseId:
        container = self.workers[0][0]
        case = Case(
            case_id=CaseId(self.ids.new()),
            tenant_id=container.settings.runtime.tenant_id,
            status=CaseStatus.OPEN,
            owner=CaseOwner.AUTOMATION,
            priority=3,
            version=1,
            opened_at=self.clock.now(),
        )
        async with container.uow_factory() as uow:
            await uow.cases.open(case)
            await uow.commit()
        return case.case_id

    async def _traversal(self) -> Traversal:
        async with self.workers[0][0].uow_factory() as uow:
            traversal = await uow.traversals.get(self._tid)
        assert traversal is not None
        return traversal

    async def _visits(self) -> list[NodeVisit]:
        async with self.workers[0][0].uow_factory() as uow:
            page = await uow.node_visits.list_for_traversal(self._tid, limit=10_000)
        return list(page.items)

    async def _open_wait(self) -> TraversalWait | None:
        async with self.workers[0][0].uow_factory() as uow:
            return await uow.waits.get_open(self._tid)

    async def _pending(self) -> list[StoredSignal]:
        async with self.workers[0][0].uow_factory() as uow:
            return list(await uow.signals.list_pending(self._tid, limit=1000))

    async def _live_expiry_timers(self) -> list[Timer]:
        async with self.workers[0][0].uow_factory() as uow:
            timers = await uow.timers.list_live(self._tid, limit=100)
        return [t for t in timers if t.purpose is TimerPurpose.PROMPT_EXPIRY]
