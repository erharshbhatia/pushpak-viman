"""Keeps each objective's status true to its runs.

`CaseStatusListener` decorates the conversation layer's `OutcomeListener`: after the inner
listener, it sets the objective's status in the same unit of work as the wake's final
checkpoint (or the cancel), so the status commits iff the run's change commits. It runs for
every trigger, including turns, starts and cancels. The write is unfenced (one live run per
objective, whose checkpoints its lease serialises), so it can never fail a checkpoint; cases
written before objectives existed (no intent) are left as they are.
"""

from engine.domain.case import CaseId
from engine.domain.clock import Clock
from engine.domain.objective import objective_status
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.port import MessagesEvent, OutcomeEvent, OutcomeListener

MAX_RUNS = 50
"""Runs read per objective; the live run and the newest ended run are the newest ones."""


class CaseStatusListener:
    """Implements `engine.runtime.port.OutcomeListener`."""

    def __init__(self, inner: OutcomeListener, *, clock: Clock) -> None:
        self._inner = inner
        self._clock = clock

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        await self._inner.on_messages(uow, event)

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        await self._inner.on_outcome(uow, event)
        await sync_objective_status(uow, event.case_id, clock=self._clock)


async def sync_objective_status(uow: UnitOfWork, case_id: CaseId, *, clock: Clock) -> None:
    case = await uow.cases.get(case_id)
    if case is None or case.intent is None:
        return
    runs = await uow.traversals.list_for_cases([case_id], limit=MAX_RUNS)
    live = next((run.status for run in runs if not run.status.is_terminal), None)
    last_ended = next((run.status for run in runs if run.status.is_terminal), None)
    status = objective_status(live=live, last_ended=last_ended)
    await uow.cases.sync_status(case_id, status=status, now=clock.now())
