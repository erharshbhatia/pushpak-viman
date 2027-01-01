"""Worker duties: fire due timers, deliver pending signals, recover crashed walks.

- Timers: `claim_due` (`FOR UPDATE SKIP LOCKED`) → mark fired → a `TIMER_FIRED` signal with
  dedupe key `timer:<timer_id>` in the same unit of work → wake the traversal. A timer is
  claimed by one worker; its signal is stored once.
- Signals: traversals announced by the notifier, plus the poll safety net
  (`list_deliverable`), are woken; the walker decides whether a pending signal matches.
- Recovery: `RUNNING` traversals whose lease expired resume from their last checkpoint; no
  completed visit runs again.
- Notices: endings and handoffs written by `NoticeListener` are sent to the connector's hook,
  with retries (`NoticeSender`), once the tick's wakes have ended.

Wakes run concurrently, at most `wake_concurrency` at once, through one `WakePool` per tick: a slow
wake (tool or model I/O) does not delay the other wakes of its tick, but the tick, and so the next
one, ends only when its slowest wake does. The phases run in order (timers, then signals, then
recovery) and each lists its work once the previous phase has handed all of its wakes to the pool,
without waiting for them to finish. A traversal is woken at most once per tick, by the first phase
that finds it: a timer's traversal, whose `TIMER_FIRED` signal is committed before any wake, is also
listed as deliverable and skipped there. With `wake_concurrency=1` wakes run one at a time: timers
in claim order, then signals, then recovery.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from engine.domain.clock import Clock
from engine.domain.errors import WriteInFlight
from engine.domain.ids import IdGenerator
from engine.domain.outcome import TraversalOutcome
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.timer import Timer
from engine.domain.traversal import TraversalId
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.runtime.durable.notices import NoticeSender
from engine.runtime.durable.wake_pool import WakePool
from engine.runtime.port import TraversalNotFound, WakeTrigger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SweepReport:
    timers_fired: int = 0
    """Timers claimed and fired (a traversal may have several), not wakes."""
    signal_wakes: int = 0
    """Traversals the signal phase woke (not those a timer already woke this tick)."""
    recovered: int = 0
    """Expired walks the recovery phase woke (not those a timer already woke this tick)."""
    notices_sent: int = 0
    """Traversal notices the connector's hook took this tick."""


class TraversalWaker(Protocol):
    """What the sweepers need of the runtime (`DurableGraphRuntime.wake`)."""

    async def wake(
        self, traversal_id: TraversalId, trigger: WakeTrigger
    ) -> TraversalOutcome | None: ...


class Sweepers:
    def __init__(
        self,
        *,
        runtime: TraversalWaker,
        uow_factory: UnitOfWorkFactory,
        notifier: WakeupNotifier,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        batch_size: int,
        wake_concurrency: int,
        notices: NoticeSender | None = None,
    ) -> None:
        if wake_concurrency < 1:
            raise ValueError(f"wake_concurrency must be at least 1, got {wake_concurrency}")
        self._runtime = runtime
        self._uow_factory = uow_factory
        self._notifier = notifier
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._batch_size = batch_size
        self._wake_concurrency = wake_concurrency
        self._notices = notices

    async def run_once(self, notified: Iterable[TraversalId] = ()) -> SweepReport:
        """One worker tick: timers first (they create signals), then signals, then recovery,
        all woken through one pool; returns once every wake of the tick has ended."""
        async with self._pool() as pool:
            fired = await self._fire_due_timers(pool)
            woken = await self._deliver_pending(pool, notified)
            recovered = await self._recover_expired(pool)
        # After the wakes, so a notice their endings wrote goes out in the same tick.
        sent = await self._notices.send_due() if self._notices is not None else 0
        return SweepReport(
            timers_fired=fired, signal_wakes=woken, recovered=recovered, notices_sent=sent
        )

    def _pool(self) -> WakePool:
        return WakePool(self._wake, limit=self._wake_concurrency)

    async def _fire_due_timers(self, pool: WakePool) -> int:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            due = await uow.timers.claim_due(now=now, limit=self._batch_size)
            for timer in due:
                await uow.timers.mark_fired(timer.timer_id, now=now)
                await uow.signals.store(self._timer_signal(timer))
            await uow.commit()
        for traversal_id in dict.fromkeys(TraversalId(t.traversal_id) for t in due):
            log.info("timer.fired", traversal_id=str(traversal_id))
            await self._notifier.notify(traversal_id)
            await pool.submit(traversal_id, WakeTrigger.TIMER)
        return len(due)

    async def _deliver_pending(self, pool: WakePool, notified: Iterable[TraversalId]) -> int:
        async with self._uow_factory() as uow:
            polled = await uow.signals.list_deliverable(limit=self._batch_size)
        woken = 0
        for traversal_id in dict.fromkeys([*notified, *polled]):
            woken += await pool.submit(traversal_id, WakeTrigger.SIGNAL)
        return woken

    async def _recover_expired(self, pool: WakePool) -> int:
        async with self._uow_factory() as uow:
            expired = await uow.traversals.list_expired_walking(
                now=self._clock.now(), limit=self._batch_size
            )
        woken = 0
        for traversal in expired:
            log.warning("traversal.recovering", traversal_id=str(traversal.id))
            woken += await pool.submit(traversal.id, WakeTrigger.RECOVERY)
        return woken

    async def _wake(self, traversal_id: TraversalId, trigger: WakeTrigger) -> None:
        """Wake one traversal. A failure is logged and isolated to that traversal (its lease
        expires and recovery retries it); it never stops the worker or the tick's other
        wakes. Cancellation and process-level errors (`BaseException`) propagate."""
        try:
            await self._runtime.wake(traversal_id, trigger)
        except TraversalNotFound:
            log.warning("wake.unknown_traversal", traversal_id=str(traversal_id))
        except WriteInFlight:
            log.info("wake.write_in_flight", traversal_id=str(traversal_id))
        except LeaseLost:
            log.warning("wake.lease_lost", traversal_id=str(traversal_id))
        except Exception:
            log.exception("wake.failed", traversal_id=str(traversal_id), trigger=trigger.value)

    def _timer_signal(self, timer: Timer) -> StoredSignal:
        return StoredSignal(
            signal_id=self._ids.new(),
            tenant_id=self._tenant_id,
            traversal_id=timer.traversal_id,
            signal=Signal(
                kind=SignalKind.TIMER_FIRED,
                dedupe_key=f"timer:{timer.timer_id}",
                payload={
                    "timer_id": str(timer.timer_id),
                    "node_id": timer.node_id,
                    "purpose": timer.purpose.value,
                },
            ),
            received_at=self._clock.now(),
        )
