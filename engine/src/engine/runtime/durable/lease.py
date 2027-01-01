"""Background lease extension while a long node runs (30 s lease, extended).

Checkpoints extend the lease after every visit; a single node that runs longer than
`extend_after` (a slow tool call, a model call) gets its lease pushed out every
`ttl / 3` until it returns, so another worker never takes over a live walk.

If the lease is lost anyway (another worker took it) or extensions keep failing past the moment
the lease would have expired, the running visit is cancelled and `held()` raises
`LeaseLostWhileRunning`: nothing more of that visit runs, and it writes no checkpoint. A write
already sent ends as `PENDING`, which recovery reconciles (ACT protocol).
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta

from engine.domain.clock import Clock
from engine.domain.traversal import TraversalId
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)


class LeaseLostWhileRunning(LeaseLost):
    """The visit was cancelled because its lease is no longer certainly this worker's."""


class LeaseKeeper:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ttl: timedelta,
        extend_after: timedelta,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ttl = ttl
        self._extend_after = extend_after

    @asynccontextmanager
    async def held(self, traversal_id: TraversalId, owner: str) -> AsyncIterator[None]:
        """Keep the lease of `traversal_id` alive for the duration of the block.

        Raises `LeaseLostWhileRunning` (cancelling the block) when the lease is lost or can no
        longer be kept."""
        visit = asyncio.current_task()
        reasons: list[str] = []

        def cancel_visit(reason: str) -> None:
            reasons.append(reason)
            if visit is not None:
                visit.cancel()

        # The lease runs out at the latest `ttl` after the last checkpoint or extension, and
        # that was no later than now: a safe (late) estimate until an extension succeeds.
        expires_at = self._clock.now() + self._ttl
        keeper = asyncio.create_task(
            self._extend_forever(traversal_id, owner, expires_at, cancel_visit)
        )
        try:
            yield
        except asyncio.CancelledError:
            if not reasons:
                raise
            self._lost(visit, traversal_id, reasons[0])
        finally:
            keeper.cancel()
            with suppress(asyncio.CancelledError):
                await keeper
        if reasons:  # the visit finished as the lease went; its result must not be used
            self._lost(visit, traversal_id, reasons[0])

    @staticmethod
    def _lost(visit: asyncio.Task[object] | None, traversal_id: TraversalId, reason: str) -> None:
        if visit is not None:
            visit.uncancel()
        raise LeaseLostWhileRunning(
            f"traversal {traversal_id}: lease lost while running ({reason})"
        )

    async def _extend_forever(
        self,
        traversal_id: TraversalId,
        owner: str,
        expires_at: datetime,
        cancel_visit: Callable[[str], None],
    ) -> None:
        await asyncio.sleep(self._extend_after.total_seconds())
        interval = max(self._ttl.total_seconds() / 3, 0.01)
        while True:
            try:
                async with self._uow_factory() as uow:
                    until = self._clock.now() + self._ttl
                    await uow.traversals.extend_lease(traversal_id, owner=owner, until=until)
                    await uow.commit()
                expires_at = until
                log.debug("lease.extended", traversal_id=str(traversal_id))
            except LeaseLost:
                log.warning("lease.lost_while_running", traversal_id=str(traversal_id))
                cancel_visit("taken by another worker")
                return
            except Exception as error:
                # A missed extension (e.g. no pooled connection in time) is retried at the next
                # interval; failing here would discard the node's work after it ran, unless the
                # lease has run out, when another worker may already be walking the traversal.
                log.warning(
                    "lease.extend_failed",
                    traversal_id=str(traversal_id),
                    error=type(error).__name__,
                )
                if self._clock.now() >= expires_at:
                    log.error("lease.expired_while_running", traversal_id=str(traversal_id))
                    cancel_visit("extension failed past expiry")
                    return
            await asyncio.sleep(interval)
