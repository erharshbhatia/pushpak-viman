"""Contract suite: `OutboxRepository` (both backends): dedupe, skip-locked claims, retries."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from engine.domain.conversation import OutboxStatus
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    new_id,
    outbound_turn,
    outbox_message,
    seed_conversation,
)

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=1)


async def test_enqueue_dedupes_on_key(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = await uow.turns.insert_outbound(outbound_turn(conv))
        message = outbox_message(turn, dedupe_key="k1")
        assert await uow.outbox.enqueue(message) == Created(message)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.outbox.enqueue(outbox_message(turn, dedupe_key="k1")) == Existing(message)


async def test_claim_due_rows_of_channel_in_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = await uow.turns.insert_outbound(outbound_turn(conv))
        second = outbox_message(turn, dedupe_key="b", created=AT + timedelta(seconds=1))
        first = outbox_message(turn, dedupe_key="a")
        future = outbox_message(turn, dedupe_key="c", due=AT + timedelta(hours=1))
        for message in (second, first, future):
            await uow.outbox.enqueue(message)
        await uow.commit()
    async with uow_factory() as uow:
        claimed = await uow.outbox.claim_pending(channel="cli", now=AT, limit=10)
        assert [m.outbox_id for m in claimed] == [first.outbox_id, second.outbox_id]
        assert await uow.outbox.claim_pending(channel="webchat", now=AT, limit=10) == []


async def test_claimed_rows_are_skipped_by_a_concurrent_unit_of_work(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = await uow.turns.insert_outbound(outbound_turn(conv))
        message = outbox_message(turn)
        await uow.outbox.enqueue(message)
        await uow.commit()
    async with uow_factory() as holder, uow_factory() as other:
        assert [
            m.outbox_id for m in await holder.outbox.claim_pending(channel="cli", now=AT, limit=5)
        ] == [message.outbox_id]
        assert await other.outbox.claim_pending(channel="cli", now=AT, limit=5) == []


async def test_delivered_rows_are_not_claimed_again(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = await uow.turns.insert_outbound(outbound_turn(conv))
        message = outbox_message(turn)
        await uow.outbox.enqueue(message)
        delivered = await uow.outbox.mark_delivered(
            message.outbox_id, now=LATER, provider_msg_id="p1"
        )
        await uow.commit()
    assert (delivered.status, delivered.delivered_at, delivered.attempts) == (
        OutboxStatus.DELIVERED,
        LATER,
        1,
    )
    assert delivered.provider_msg_id == "p1"
    async with uow_factory() as uow:
        assert await uow.outbox.claim_pending(channel="cli", now=LATER, limit=5) == []


async def test_failed_rows_retry_at_their_time_and_dead_rows_never(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = await uow.turns.insert_outbound(outbound_turn(conv))
        retry = outbox_message(turn, dedupe_key="retry")
        dead = outbox_message(turn, dedupe_key="dead")
        await uow.outbox.enqueue(retry)
        await uow.outbox.enqueue(dead)
        failed = await uow.outbox.mark_failed(retry.outbox_id, error="timeout", retry_at=LATER)
        gone = await uow.outbox.mark_failed(dead.outbox_id, error="rejected", retry_at=None)
        await uow.commit()
    assert (failed.status, failed.attempts, failed.next_attempt_at, failed.last_error) == (
        OutboxStatus.FAILED,
        1,
        LATER,
        "timeout",
    )
    assert gone.status is OutboxStatus.DEAD
    async with uow_factory() as uow:
        assert await uow.outbox.claim_pending(channel="cli", now=AT, limit=5) == []
        due = await uow.outbox.claim_pending(channel="cli", now=LATER, limit=5)
        assert [m.outbox_id for m in due] == [retry.outbox_id]


async def test_marking_unknown_row_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.outbox.mark_delivered(new_id(), now=AT)
        with pytest.raises(NotFound):
            await uow.outbox.mark_failed(new_id(), error="x", retry_at=None)


async def test_voice_terminal_reply_lock_and_reservation_are_scoped_to_one_call(
    uow_factory: Factory,
) -> None:
    tenant, call = "test", "call-1"
    winner = new_id()
    async with uow_factory() as first, uow_factory() as concurrent:
        assert await first.outbox.try_lock_voice_delivery(tenant, call)
        await first.outbox.save_voice_terminal_reply(tenant, call, winner)
        assert not await concurrent.outbox.try_lock_voice_delivery(tenant, call)
        assert await concurrent.outbox.try_lock_voice_delivery(tenant, "call-2")
        assert await concurrent.outbox.try_lock_voice_delivery("other", call)
        assert await concurrent.outbox.voice_terminal_reply(tenant, call) is None
        await first.commit()
        assert await concurrent.outbox.try_lock_voice_delivery(tenant, call)
        assert await concurrent.outbox.voice_terminal_reply(tenant, call) == winner
        await concurrent.outbox.save_voice_terminal_reply(tenant, call, new_id())
        await concurrent.commit()
    async with uow_factory() as reopened:
        assert await reopened.outbox.voice_terminal_reply(tenant, call) == winner
        assert await reopened.outbox.voice_terminal_reply(tenant, "call-2") is None
        assert await reopened.outbox.voice_terminal_reply("other", call) is None
