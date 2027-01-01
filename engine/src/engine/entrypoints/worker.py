"""`engine-worker` loop: timer sweeper, signal dispatcher, recovery sweeper.

Wakes on `LISTEN/NOTIFY` (via the `WakeupNotifier`) and polls every `poll_interval_s` as a
safety net, so a lost notification only delays work.
"""

import asyncio
from collections.abc import Awaitable, Callable

from engine.domain.traversal import TraversalId
from engine.observability.logging import get_logger
from engine.persistence.ports.notifier import WakeupNotifier
from engine.runtime.durable.sweepers import Sweepers, SweepReport

log = get_logger(__name__)

type TickHook = Callable[[SweepReport], Awaitable[None]]
type Sleep = Callable[[float], Awaitable[None]]

BACKOFF_START_S = 1.0
BACKOFF_CAP_S = 30.0


async def run_worker(
    sweepers: Sweepers,
    notifier: WakeupNotifier,
    *,
    poll_interval_s: float,
    stop: asyncio.Event,
    on_tick: TickHook | None = None,
    sleep: Sleep = asyncio.sleep,
) -> None:
    """Run worker ticks until `stop` is set.

    A tick that raises (a dropped database connection, a pool timeout) is logged and retried
    after a backoff that doubles up to `BACKOFF_CAP_S` and resets after a good tick, so one
    transient fault never ends the process (and, under honcho, the whole stack).
    """
    log.info("worker.started", poll_interval_s=poll_interval_s)
    notified: frozenset[TraversalId] = frozenset()
    backoff_s = BACKOFF_START_S
    while not stop.is_set():
        try:
            report = await sweepers.run_once(notified)
            if on_tick is not None:
                await on_tick(report)
            notified = await notifier.wait(timeout_s=poll_interval_s)
        except Exception:
            log.exception("worker.tick_failed", retry_in_s=backoff_s)
            notified = frozenset()
            await _sleep_unless_stopped(sleep, backoff_s, stop)
            backoff_s = min(backoff_s * 2, BACKOFF_CAP_S)
        else:
            backoff_s = BACKOFF_START_S
    log.info("worker.stopped")


async def _sleep_unless_stopped(sleep: Sleep, seconds: float, stop: asyncio.Event) -> None:
    """Sleep `seconds`, returning early the moment `stop` is set."""
    sleeping = asyncio.ensure_future(sleep(seconds))
    stopping = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({sleeping, stopping}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        sleeping.cancel()
        stopping.cancel()
