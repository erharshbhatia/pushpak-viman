"""`CaseStatusListener` keeps an objective's status true to its runs, in the
unit of work of the run's final checkpoint (memory store; the repository contract suites
cover Postgres)."""

from dataclasses import replace
from datetime import timedelta

import pytest

from engine.conversation.case_status import CaseStatusListener
from engine.domain.case import Case, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.outcome import Completed
from engine.domain.traversal import TraversalStatus
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.runtime.port import NoOutcomeListener, OutcomeEvent, WakeTrigger
from tests.persistence.contracts.builders import AT, case, published_graph, traversal

S = TraversalStatus


async def _seed(store: MemoryStore, *runs: S, intent: str | None = "INTENT_A") -> Case:
    objective = replace(case(), intent=intent)
    async with MemoryUnitOfWork(store) as uow:
        await uow.graphs.publish(published_graph())
        await uow.cases.open(objective)
        for n, status in enumerate(runs):
            run = replace(
                traversal(objective.case_id, status=status, owner=None),
                created_at=AT + timedelta(minutes=n),
            )
            await uow.traversals.create(run)
        await uow.commit()
    return objective


def _event(objective: Case, trigger: WakeTrigger = WakeTrigger.SIGNAL) -> OutcomeEvent:
    return OutcomeEvent(
        traversal_id=traversal(objective.case_id).id,
        case_id=objective.case_id,
        trigger=trigger,
        outcome=Completed(status="COMPLETED"),
    )


async def _status(store: MemoryStore, objective: Case) -> Case:
    async with MemoryUnitOfWork(store) as uow:
        stored = await uow.cases.get(objective.case_id)
    assert stored is not None
    return stored


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ((S.AWAITING_INPUT,), CaseStatus.WAITING),
        ((S.FAILED, S.WAITING_EVENT), CaseStatus.WAITING),
        ((S.RUNNING,), CaseStatus.OPEN),
        ((S.COMPLETED,), CaseStatus.RESOLVED),
        ((S.COMPLETED, S.FAILED), CaseStatus.OPEN),
        ((S.FAILED, S.COMPLETED), CaseStatus.RESOLVED),
        ((S.CANCELLED,), CaseStatus.CLOSED),
    ],
)
async def test_status_follows_the_runs_for_every_trigger(
    runs: tuple[S, ...], expected: CaseStatus, frozen_clock: FrozenClock
) -> None:
    store = MemoryStore()
    objective = await _seed(store, *runs)
    listener = CaseStatusListener(NoOutcomeListener(), clock=frozen_clock)
    for trigger in (WakeTrigger.TURN, WakeTrigger.CANCEL):
        async with MemoryUnitOfWork(store) as uow:
            await listener.on_outcome(uow, _event(objective, trigger))
            await uow.commit()
    stored = await _status(store, objective)
    assert stored.status is expected
    assert (stored.closed_at is not None) is (expected is CaseStatus.CLOSED)


async def test_a_rolled_back_checkpoint_leaves_the_status_unchanged(
    frozen_clock: FrozenClock,
) -> None:
    store = MemoryStore()
    objective = await _seed(store, S.COMPLETED)
    listener = CaseStatusListener(NoOutcomeListener(), clock=frozen_clock)
    async with MemoryUnitOfWork(store) as uow:
        await listener.on_outcome(uow, _event(objective))
        # No commit: the checkpoint's unit of work rolls back.
    assert (await _status(store, objective)).status is CaseStatus.OPEN


async def test_a_case_written_before_objectives_is_never_restatused(
    frozen_clock: FrozenClock,
) -> None:
    store = MemoryStore()
    legacy = await _seed(store, S.COMPLETED, S.CANCELLED, intent=None)
    listener = CaseStatusListener(NoOutcomeListener(), clock=frozen_clock)
    async with MemoryUnitOfWork(store) as uow:
        await listener.on_outcome(uow, _event(legacy))
        await uow.commit()
    assert await _status(store, legacy) == legacy
