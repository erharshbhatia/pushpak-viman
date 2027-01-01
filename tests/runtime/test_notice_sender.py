"""`NoticeSender`: one notice claimed at a time under its own lease, a tick that stops
at the first failed call or after one call limit, and marks fenced by the lease."""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta

import pytest

from engine.bootstrap import Container, build_container
from engine.domain.clock import FrozenClock
from engine.domain.traversal import Traversal
from engine.domain.traversal_notice import NoticeKind, NoticeStatus, TraversalNotice
from engine.runtime.durable.notices import NoticeDelivery, NoticeSender
from tests.conftest import make_settings
from tests.persistence.contracts.builders import AT, new_id, seed_traversal

LIMIT = timedelta(seconds=15)

type Hook = Callable[[TraversalNotice], Awaitable[None]]


@pytest.fixture
async def container() -> AsyncIterator[Container]:
    built = build_container(
        make_settings(), clock=FrozenClock(AT), persistence="memory", configure_logs=False
    )
    try:
        yield built
    finally:
        await built.aclose()


def _clock(container: Container) -> FrozenClock:
    clock = container.clock
    assert isinstance(clock, FrozenClock)
    return clock


async def _due(container: Container, count: int) -> tuple[Traversal, list[TraversalNotice]]:
    async with container.uow_factory() as uow:
        run = await seed_traversal(uow)
        rows = [
            TraversalNotice(
                notice_id=new_id(),
                tenant_id=run.tenant_id,
                dedupe_key=f"{run.id}:{n}",
                traversal_id=run.id,
                graph_id=run.graph_id,
                graph_version=run.graph_version,
                kind=NoticeKind.ENDED,
                end_status="COMPLETED",
                outcome="DONE",
                created_at=AT + timedelta(seconds=n),
                next_attempt_at=AT,
            )
            for n in range(count)
        ]
        for row in rows:
            await uow.traversal_notices.add(row)
        await uow.commit()
    return run, rows


def _sender(container: Container, hook: Hook) -> NoticeSender:
    return NoticeSender(
        hook,
        uow_factory=container.uow_factory,
        clock=container.clock,
        delivery=NoticeDelivery(
            timeout=LIMIT,
            retry_after=timedelta(seconds=5),
            retry_cap=timedelta(hours=1),
            max_attempts=12,
            batch_size=50,
        ),
    )


async def _stored(container: Container, run: Traversal) -> list[TraversalNotice]:
    async with container.uow_factory() as uow:
        return await uow.traversal_notices.list_for_traversal(run.id, limit=10)


async def test_a_tick_stops_at_the_first_failed_call(container: Container) -> None:
    run, _ = await _due(container, 3)
    calls: list[TraversalNotice] = []

    async def down(notice: TraversalNotice) -> None:
        calls.append(notice)
        raise ConnectionError("the backend is down")

    assert await _sender(container, down).send_due() == 0
    assert len(calls) == 1
    first, *rest = await _stored(container, run)
    assert (first.status, first.attempts) == (NoticeStatus.FAILED, 1)
    # The rest were never claimed: due now, for the next tick.
    assert [(n.status, n.next_attempt_at) for n in rest] == [(NoticeStatus.PENDING, AT)] * 2


async def test_each_notice_gets_its_own_lease_and_a_tick_ends_after_one_call_limit(
    container: Container,
) -> None:
    run, _ = await _due(container, 3)
    clock = _clock(container)

    async def slow(notice: TraversalNotice) -> None:
        clock.advance(timedelta(seconds=10))

    assert await _sender(container, slow).send_due() == 2
    sent, also_sent, waiting = await _stored(container, run)
    assert (sent.status, sent.sent_at) == (NoticeStatus.SENT, AT + timedelta(seconds=10))
    # Claimed at 10 s, after the first call: its lease started then, not with the tick.
    assert (also_sent.status, also_sent.sent_at) == (NoticeStatus.SENT, AT + timedelta(seconds=20))
    # 20 s in, past the 15 s limit: no new claim this tick.
    assert (waiting.status, waiting.next_attempt_at) == (NoticeStatus.PENDING, AT)


async def test_a_sender_that_lost_its_lease_leaves_the_newer_attempt_alone(
    container: Container,
) -> None:
    run, [row] = await _due(container, 1)
    clock = _clock(container)

    async def stalls_past_its_lease(notice: TraversalNotice) -> None:
        clock.advance(LIMIT * 2)  # the lease runs out; another worker sends the notice
        async with container.uow_factory() as uow:
            [taken] = await uow.traversal_notices.claim_due(
                now=clock.now(), lease_until=clock.now() + LIMIT * 2, limit=1
            )
            await uow.traversal_notices.mark_sent(
                row.notice_id, lease=taken.next_attempt_at, now=clock.now()
            )
            await uow.commit()
        raise TimeoutError

    assert await _sender(container, stalls_past_its_lease).send_due() == 0
    [stored] = await _stored(container, run)
    assert (stored.status, stored.attempts, stored.last_error) == (NoticeStatus.SENT, 1, None)
