"""Run the worker's duties synchronously until the simulated world stops changing.

The harness has no background worker: after every action it fires due timers, delivers
pending signals, and recovers expired walks itself, round after round, until a
round fires no timer, recovers nothing, and advances no traversal. A buffered signal that
no wait accepts yet keeps its traversal on the poll list, so "nothing left to wake" would
never be reached; progress is measured by the traversals' visit logs instead.
"""

from collections.abc import Awaitable, Callable, Sequence

from engine.domain.traversal import TraversalId, TraversalStatus
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.runtime.durable.sweepers import Sweepers

MAX_ROUNDS = 25

type Progress = dict[TraversalId, tuple[TraversalStatus, int]]
type ExtraDuty = Callable[[], Awaitable[int]]
"""Another synchronous duty per round (e.g. an outbox or intake pass); returns work done."""


class WorldDidNotSettle(RuntimeError):
    """The world kept changing for `MAX_ROUNDS` rounds (a timer or signal loop): a bug."""


async def settle(
    sweepers: Sweepers,
    uow_factory: UnitOfWorkFactory,
    *,
    extra: Sequence[ExtraDuty] = (),
    max_rounds: int = MAX_ROUNDS,
) -> int:
    """Rounds run until quiet (0 when nothing was due)."""
    for rounds in range(max_rounds):
        before = await _progress(uow_factory)
        report = await sweepers.run_once()
        extra_work = sum([await duty() for duty in extra])
        after = await _progress(uow_factory)
        if not (report.timers_fired or report.recovered or extra_work) and before == after:
            return rounds
    raise WorldDidNotSettle(f"the world was still changing after {max_rounds} rounds")


async def _progress(uow_factory: UnitOfWorkFactory) -> Progress:
    """Status and last visit of every traversal that has something to deliver."""
    async with uow_factory() as uow:
        ids = await uow.signals.list_deliverable(limit=1000)
        progress: Progress = {}
        for traversal_id in ids:
            traversal = await uow.traversals.get(traversal_id)
            if traversal is not None:
                progress[traversal_id] = (traversal.status, traversal.last_visit_seq)
    return progress
