"""Contract suite: `ConversationRepository` (both backends): one open conversation per contact."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.conversation import ConversationId, ConversationOwner, ConversationStatus
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, conversation, new_id, seed_contact

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


async def test_open_then_get_round_trips(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        contact = await seed_contact(uow)
        built = conversation(contact.contact_id)
        assert await uow.conversations.open(built) == Created(built)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.conversations.get(built.conversation_id) == built
        assert await uow.conversations.find_open_for_contact(contact.contact_id) == built


async def test_second_open_for_same_contact_returns_existing(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        contact = await seed_contact(uow)
        first = conversation(contact.contact_id)
        await uow.conversations.open(first)
        await uow.commit()
    async with uow_factory() as uow:
        result = await uow.conversations.open(conversation(contact.contact_id))
        assert result == Existing(first)


async def test_close_allows_a_new_open_conversation(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        contact = await seed_contact(uow)
        first = conversation(contact.contact_id)
        await uow.conversations.open(first)
        closed = await uow.conversations.close(first.conversation_id, now=LATER)
        assert (closed.status, closed.closed_at) == (ConversationStatus.CLOSED, LATER)
        again = await uow.conversations.close(first.conversation_id, now=LATER + timedelta(hours=1))
        assert again.closed_at == LATER
        second = conversation(contact.contact_id)
        assert await uow.conversations.open(second) == Created(second)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.conversations.find_open_for_contact(contact.contact_id) == second


async def test_channel_session_lookup_includes_closed_conversations(uow_factory: Factory) -> None:
    session_id = new_id()
    async with uow_factory() as uow:
        contact = await seed_contact(uow)
        built = conversation(contact.contact_id)
        await uow.conversations.lock_channel_session_routing(contact.contact_id, session_id)
        await uow.conversations.open(built)
        attached = await uow.conversations.attach_channel_session(
            built.conversation_id, session_id, received_at=AT
        )
        assert attached == replace(
            built, channel_session_id=session_id, channel_session_received_at=AT
        )
        closed = await uow.conversations.close(built.conversation_id, now=LATER)
        replacement = conversation(contact.contact_id)
        assert await uow.conversations.open(replacement) == Created(replacement)
        await uow.commit()
    async with uow_factory() as uow:
        assert (
            await uow.conversations.find_by_channel_session(built.tenant_id, session_id) == closed
        )
        assert await uow.conversations.find_by_channel_session("other", session_id) is None


async def test_set_owner_and_touch(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        contact = await seed_contact(uow)
        built = conversation(contact.contact_id)
        await uow.conversations.open(built)
        owned = await uow.conversations.set_owner(
            built.conversation_id, owner=ConversationOwner.AGENT
        )
        await uow.conversations.touch(built.conversation_id, last_turn_at=LATER)
        await uow.commit()
    assert owned.owner is ConversationOwner.AGENT
    async with uow_factory() as uow:
        stored = await uow.conversations.get(built.conversation_id)
    assert stored == replace(built, owner=ConversationOwner.AGENT, last_turn_at=LATER)


async def test_unknown_conversation_raises_not_found(uow_factory: Factory) -> None:
    unknown = ConversationId(new_id())
    async with uow_factory() as uow:
        assert await uow.conversations.get(unknown) is None
        with pytest.raises(NotFound):
            await uow.conversations.set_owner(unknown, owner=ConversationOwner.AGENT)
        with pytest.raises(NotFound):
            await uow.conversations.touch(unknown, last_turn_at=AT)
        with pytest.raises(NotFound):
            await uow.conversations.close(unknown, now=AT)
