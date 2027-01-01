"""`SavedChatRepository` on both backends."""

from dataclasses import replace
from datetime import timedelta

from engine.domain.conversation import Conversation
from engine.domain.conversation_history import SavedChat
from engine.domain.turn import TurnId
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_conversation


def _saved(row: Conversation, *, name: str, minutes: int = 0) -> SavedChat:
    at = AT + timedelta(minutes=minutes)
    return SavedChat(
        saved_chat_id=new_id(),
        tenant_id=TENANT,
        conversation_id=row.conversation_id,
        name=name,
        share_token=f"token-{new_id()}",
        through_at=at,
        through_turn_id=TurnId(new_id()),
        messages=minutes,
        created_at=at,
        updated_at=at,
    )


async def test_saving_a_chat_again_moves_it_on_and_keeps_its_link(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        row = await seed_conversation(uow)
        first = await uow.saved_chats.save(_saved(row, name="One"))
        await uow.commit()
        again = _saved(row, name="Two", minutes=5)
        second = await uow.saved_chats.save(again)
        await uow.commit()
        assert second == replace(
            again,
            saved_chat_id=first.saved_chat_id,
            share_token=first.share_token,
            created_at=first.created_at,
        )
        store = uow.saved_chats
        assert await store.get(TENANT, first.saved_chat_id) == second
        assert await store.find_by_token(TENANT, first.share_token) == second
        assert await store.find_by_token(TENANT, again.share_token) is None
        assert await store.find_for_conversation(TENANT, row.conversation_id) == second
        assert await store.get("other", first.saved_chat_id) is None
        assert await store.find_by_token("other", first.share_token) is None


async def test_saved_chats_are_listed_renamed_and_deleted(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        old = await seed_conversation(uow)
        new = await seed_conversation(uow)
        a = await uow.saved_chats.save(_saved(old, name="A"))
        b = await uow.saved_chats.save(_saved(new, name="B", minutes=1))
        await uow.commit()
        assert await uow.saved_chats.list_for(TENANT, limit=10) == [b, a]
        assert await uow.saved_chats.list_for(TENANT, limit=1) == [b]
        later = AT + timedelta(hours=1)
        renamed = await uow.saved_chats.rename(TENANT, a.saved_chat_id, name="Z", now=later)
        assert renamed == replace(a, name="Z", updated_at=later)
        assert await uow.saved_chats.rename("other", a.saved_chat_id, name="Q", now=later) is None
        assert await uow.saved_chats.delete("other", a.saved_chat_id) is False
        assert await uow.saved_chats.delete(TENANT, a.saved_chat_id) is True
        assert await uow.saved_chats.delete(TENANT, a.saved_chat_id) is False
        await uow.commit()
        assert await uow.saved_chats.list_for(TENANT, limit=10) == [b]
        assert await uow.conversations.get(old.conversation_id) is not None
