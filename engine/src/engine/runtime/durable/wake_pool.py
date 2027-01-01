"""Bounded concurrent wakes for one worker tick.

The sweepers hand every traversal they find in a tick to one `WakePool`. It runs at most
`limit` wakes at once and each traversal at most once per pool, so a traversal found by both
the timer and the signal phase is woken once (its lease would refuse the second wake anyway,
as `TraversalBusy` work wasted). A slot is taken before a wake's task is created, so wakes
start in submission order; with `limit=1` they run one at a time in submission order.

Failures: the wake function isolates every `Exception` itself (`Sweepers._wake`), so one
failing wake never stops the others. Anything else escaping a wake (cancellation at shutdown,
`KeyboardInterrupt`, a process death simulated in tests) means the process is going down:
the other wakes are cancelled, which leaves each traversal at its last checkpoint with its
lease expiring into the recovery sweep, and the first such error is raised
unwrapped. An `Exception` raised by the submitting code (a failed listing query) lets the
wakes already running finish before it propagates.
"""

import asyncio
from collections.abc import Callable, Coroutine
from types import TracebackType
from typing import Self

from engine.domain.traversal import TraversalId
from engine.runtime.port import WakeTrigger

type Wake = Callable[[TraversalId, WakeTrigger], Coroutine[object, object, None]]


class WakePool:
    """Runs `wake(traversal_id, trigger)` for submitted traversals, at most `limit` at once
    and each traversal at most once; exiting the context waits for all of them."""

    def __init__(self, wake: Wake, *, limit: int) -> None:
        """`limit` (at least 1) is how many wakes may run at the same time."""
        if limit < 1:
            raise ValueError(f"wake limit must be at least 1, got {limit}")
        self._wake = wake
        self._slots = asyncio.Semaphore(limit)
        self._submitted: set[TraversalId] = set()
        self._group = asyncio.TaskGroup()

    async def __aenter__(self) -> Self:
        await self._group.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Wait for every submitted wake. Returns normally (letting an `Exception` from the
        block propagate after the drain), or raises the error that ended the pool."""
        drain = exc is None or isinstance(exc, Exception)
        try:
            if drain:
                await self._group.__aexit__(None, None, None)
            else:
                await self._group.__aexit__(exc_type, exc, tb)
        except BaseExceptionGroup as failed:
            if isinstance(exc, Exception):
                raise _first(failed) from exc  # keep the block's own error in the chain
            raise _first(failed) from None

    async def submit(self, traversal_id: TraversalId, trigger: WakeTrigger) -> bool:
        """Start a wake of `traversal_id` once a slot is free (waits for one). Returns False,
        doing nothing, if this pool already woke that traversal."""
        if traversal_id in self._submitted:
            return False
        self._submitted.add(traversal_id)
        await self._slots.acquire()
        try:
            task = self._group.create_task(
                self._wake(traversal_id, trigger), name=f"wake:{trigger.value}:{traversal_id}"
            )
        except BaseException:
            self._slots.release()
            raise
        # A done-callback also runs for a task cancelled before its first step.
        task.add_done_callback(lambda _: self._slots.release())
        return True


def _first(group: BaseExceptionGroup[BaseException]) -> BaseException:
    """The first error in a (possibly nested) group, preferring one that is not a cancel."""
    leaves: list[BaseException] = []
    pending: list[BaseException] = [group]
    while pending:
        error = pending.pop(0)
        if isinstance(error, BaseExceptionGroup):
            pending[:0] = list(error.exceptions)
        else:
            leaves.append(error)
    for error in leaves:
        if not isinstance(error, asyncio.CancelledError):
            return error
    return leaves[0]
