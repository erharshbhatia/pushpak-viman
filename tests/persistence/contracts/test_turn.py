"""Contract suite: `TurnRepository` (both backends): inbound dedupe, pending queue, recency."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.turn import TurnId
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    inbound_turn,
    new_id,
    outbound_turn,
    seed_conversation,
)

type Factory = Callable[[], UnitOfWork]


async def test_inbound_insert_dedupes_on_channel_message_id(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        first = inbound_turn(conv, msg_id="wamid-1")
        assert await uow.turns.insert_inbound(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        again = await uow.turns.insert_inbound(inbound_turn(conv, msg_id="wamid-1"))
        assert again == Existing(first)
        assert await uow.turns.get(first.turn_id) == first


async def test_outbound_insert_and_duplicate_id(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        reply = outbound_turn(conv)
        assert await uow.turns.insert_outbound(reply) == reply
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.turns.get(reply.turn_id) == reply
        with pytest.raises(AlreadyExists):
            await uow.turns.insert_outbound(reply)


async def test_pending_is_unprocessed_inbound_oldest_first(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        later = inbound_turn(conv, at=AT + timedelta(seconds=2))
        earlier = inbound_turn(conv, at=AT + timedelta(seconds=1))
        for turn in (later, earlier):
            await uow.turns.insert_inbound(turn)
        await uow.turns.insert_outbound(outbound_turn(conv))
        await uow.commit()
    async with uow_factory() as uow:
        pending = await uow.turns.list_pending(conv.conversation_id, limit=10)
        assert [t.turn_id for t in pending] == [earlier.turn_id, later.turn_id]
        processed = await uow.turns.mark_processed(
            earlier.turn_id, now=AT + timedelta(seconds=5), understanding={"act": "ANSWER"}
        )
        await uow.commit()
    assert processed == replace(
        earlier, processed_at=AT + timedelta(seconds=5), understanding={"act": "ANSWER"}
    )
    async with uow_factory() as uow:
        pending = await uow.turns.list_pending(conv.conversation_id, limit=10)
        assert [t.turn_id for t in pending] == [later.turn_id]
        assert await uow.turns.get(earlier.turn_id) == processed


async def test_recent_is_newest_first_and_bounded(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turns = [inbound_turn(conv, at=AT + timedelta(seconds=i)) for i in range(3)]
        for turn in turns:
            await uow.turns.insert_inbound(turn)
        await uow.commit()
    async with uow_factory() as uow:
        recent = await uow.turns.recent(conv.conversation_id, limit=2)
    assert [t.turn_id for t in recent] == [turns[2].turn_id, turns[1].turn_id]


async def test_mark_processed_of_unknown_turn_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.turns.mark_processed(TurnId(new_id()), now=AT)


async def test_record_plan_stores_the_record_and_leaves_the_turn_pending(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        conv = await seed_conversation(uow)
        turn = inbound_turn(conv, at=AT)
        await uow.turns.insert_inbound(turn)
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.turns.record_plan(
            turn.turn_id, understanding={"version": 2, "plan": {"rule": "answer"}}
        )
        await uow.commit()
    assert stored == replace(turn, understanding={"version": 2, "plan": {"rule": "answer"}})
    async with uow_factory() as uow:
        pending = await uow.turns.list_pending(conv.conversation_id, limit=10)
        assert pending == [stored]
        with pytest.raises(NotFound):
            await uow.turns.record_plan(TurnId(new_id()), understanding={})
    async with uow_factory() as uow:
        await uow.turns.mark_processed(turn.turn_id, now=AT)
        await uow.commit()
    async with uow_factory() as uow:
        # A processed turn's record is final: a late holder cannot replace it.
        with pytest.raises(NotFound):
            await uow.turns.record_plan(turn.turn_id, understanding={"version": 2})
