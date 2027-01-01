"""The worker tick deletes correlations past their TTL, and only those."""

import asyncio
from datetime import timedelta

from engine.bootstrap import build_worker_tick
from engine.domain.clock import FrozenClock
from engine.domain.correlation import Correlation
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId
from engine.entrypoints.worker import run_worker
from engine.runtime.durable.sweepers import SweepReport
from tests.runtime.harness import Harness, harness

SOURCE = "order_callback"


def correlation(
    harness: Harness, traversal_id: TraversalId, key: str, *, hours: int
) -> Correlation:
    now = harness.clock.now()
    return Correlation(
        tenant_id="default",
        source=SOURCE,
        correlation_key=key,
        traversal_id=traversal_id,
        node_id="create_order",
        registered_at=now,
        expires_at=now + timedelta(hours=hours),
    )


async def test_the_worker_tick_expires_correlations(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with harness(frozen_clock, seeded_ids) as h:
        traversal_id = (await h.start()).traversal_id
        async with h.container.uow_factory() as uow:
            await uow.correlations.register(correlation(h, traversal_id, "old", hours=1))
            await uow.correlations.register(correlation(h, traversal_id, "fresh", hours=10))
            await uow.commit()
        frozen_clock.advance(timedelta(hours=2))
        stop = asyncio.Event()
        tick = build_worker_tick(h.container)

        async def on_tick(report: SweepReport) -> None:
            await tick(report)
            stop.set()

        await run_worker(
            h.bundle.sweepers,
            h.container.notifier,
            poll_interval_s=0.01,
            stop=stop,
            on_tick=on_tick,
        )

        async with h.container.uow_factory() as uow:
            now = frozen_clock.now()
            assert await uow.correlations.expire(now=now, limit=10) == 0  # already deleted
            live = await uow.correlations.list_for_traversal(traversal_id, now=now, limit=10)
    assert [c.correlation_key for c in live] == ["fresh"]
