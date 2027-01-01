"""Contract suite: `TraversalNoticeRepository` (both backends): dedupe, leased skip-locked
claims, marks fenced by the lease, sent, retries and giving up."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.traversal import Traversal
from engine.domain.traversal_notice import NoticeKind, NoticeStatus, TraversalNotice
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=1)
LEASE = AT + timedelta(seconds=30)


def notice(
    traversal: Traversal,
    key: str = "ended",
    *,
    created: timedelta = timedelta(0),
    due: timedelta = timedelta(0),
) -> TraversalNotice:
    return TraversalNotice(
        notice_id=new_id(),
        tenant_id=traversal.tenant_id,
        dedupe_key=f"{traversal.id}:{key}",
        traversal_id=traversal.id,
        graph_id=traversal.graph_id,
        graph_version=traversal.graph_version,
        kind=NoticeKind.ENDED,
        end_status="COMPLETED",
        outcome="DONE",
        created_at=AT + created,
        next_attempt_at=AT + due,
    )


async def test_add_dedupes_on_key(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        first = notice(run)
        assert await uow.traversal_notices.add(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversal_notices.add(notice(run)) == Existing(first)
        assert await uow.traversal_notices.list_for_traversal(run.id, limit=10) == [first]


async def test_a_handoff_keeps_its_fields(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        handed = replace(
            notice(run, "handoff:1"),
            kind=NoticeKind.HANDED_OFF,
            end_status=None,
            outcome=None,
            reason="CUSTOMER_REQUEST",
            channel="whatsapp",
            turn_session_id="019ad2c4-0000-7000-8000-0000008f3a1c",
        )
        await uow.traversal_notices.add(handed)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversal_notices.list_for_traversal(run.id, limit=10) == [handed]


async def test_an_ending_keeps_the_chat_status_it_states(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        await uow.traversal_notices.add(replace(notice(run), chat_status="RESOLVED"))
        await uow.commit()
    async with uow_factory() as uow:
        [claimed] = await uow.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=1)
        assert claimed.chat_status == "RESOLVED"


async def test_claim_due_in_order_and_leases_what_it_claims(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        second = notice(run, "b", created=timedelta(seconds=1))
        first = notice(run, "a")
        future = notice(run, "c", due=timedelta(hours=1))
        for row in (second, first, future):
            await uow.traversal_notices.add(row)
        await uow.commit()
    async with uow_factory() as uow:
        claimed = await uow.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=10)
        await uow.commit()
    assert [n.notice_id for n in claimed] == [first.notice_id, second.notice_id]
    assert {n.next_attempt_at for n in claimed} == {LEASE}
    async with uow_factory() as uow:
        # Claimed rows wait for their lease: a sender that stopped leaves them to a later tick.
        assert await uow.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=10) == []
        again = await uow.traversal_notices.claim_due(now=LEASE, lease_until=LATER, limit=10)
    assert [n.notice_id for n in again] == [first.notice_id, second.notice_id]


async def test_rows_held_by_another_unit_of_work_are_skipped(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        row = notice(run)
        await uow.traversal_notices.add(row)
        await uow.commit()
    async with uow_factory() as holder, uow_factory() as other:
        held = await holder.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=5)
        assert [n.notice_id for n in held] == [row.notice_id]
        assert await other.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=5) == []


async def test_sent_rows_are_not_claimed_again(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        row = notice(run)
        await uow.traversal_notices.add(row)
        sent = await uow.traversal_notices.mark_sent(row.notice_id, lease=AT, now=LATER)
        await uow.commit()
    assert (sent.status, sent.sent_at, sent.attempts) == (NoticeStatus.SENT, LATER, 1)
    async with uow_factory() as uow:
        assert await uow.traversal_notices.claim_due(now=LATER, lease_until=LEASE, limit=5) == []


async def test_failed_rows_retry_at_their_time_and_dead_rows_never(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        retry, dead = notice(run, "retry"), notice(run, "dead")
        await uow.traversal_notices.add(retry)
        await uow.traversal_notices.add(dead)
        failed = await uow.traversal_notices.mark_failed(
            retry.notice_id, lease=AT, error="timeout", retry_at=LATER
        )
        gone = await uow.traversal_notices.mark_failed(
            dead.notice_id, lease=AT, error="down", retry_at=None
        )
        await uow.commit()
    assert (failed.status, failed.attempts, failed.next_attempt_at, failed.last_error) == (
        NoticeStatus.FAILED,
        1,
        LATER,
        "timeout",
    )
    assert gone.status is NoticeStatus.DEAD
    async with uow_factory() as uow:
        assert await uow.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=5) == []
        due = await uow.traversal_notices.claim_due(now=LATER, lease_until=LEASE, limit=5)
    assert [n.notice_id for n in due] == [retry.notice_id]


async def test_marking_an_unknown_row_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.traversal_notices.mark_sent(new_id(), lease=AT, now=AT)
        with pytest.raises(NotFound):
            await uow.traversal_notices.mark_failed(new_id(), lease=AT, error="x", retry_at=None)


async def test_a_mark_under_a_lost_lease_raises_and_keeps_the_newer_attempt(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        row = notice(run)
        await uow.traversal_notices.add(row)
        await uow.commit()
    async with uow_factory() as uow:
        [stale] = await uow.traversal_notices.claim_due(now=AT, lease_until=LEASE, limit=1)
        await uow.commit()
    async with uow_factory() as uow:
        # The first sender's lease ran out; another worker claims the notice and sends it.
        [fresh] = await uow.traversal_notices.claim_due(now=LEASE, lease_until=LATER, limit=1)
        await uow.traversal_notices.mark_sent(row.notice_id, lease=fresh.next_attempt_at, now=LATER)
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.traversal_notices.mark_failed(
                row.notice_id, lease=stale.next_attempt_at, error="late", retry_at=LATER
            )
        with pytest.raises(LeaseLost):
            await uow.traversal_notices.mark_sent(
                row.notice_id, lease=fresh.next_attempt_at, now=LATER
            )
    async with uow_factory() as uow:
        [stored] = await uow.traversal_notices.list_for_traversal(run.id, limit=10)
    assert (stored.status, stored.attempts, stored.last_error) == (NoticeStatus.SENT, 1, None)


async def test_list_for_traversal_is_bounded_oldest_first(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        run = await seed_traversal(uow)
        rows = [notice(run, str(n), created=timedelta(seconds=n)) for n in range(3)]
        for row in rows:
            await uow.traversal_notices.add(row)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversal_notices.list_for_traversal(run.id, limit=2) == rows[:2]
