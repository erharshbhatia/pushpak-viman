from datetime import timedelta

from engine.domain.conversation import ConversationId
from engine.domain.prefetch import PrefetchSnapshot
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.persistence.contracts.builders import AT, new_id, seed_conversation

EXPIRES = AT + timedelta(seconds=60)


async def test_snapshot_round_trips_and_expires_at_the_boundary(
    uow_factory: UnitOfWorkFactory,
) -> None:
    snapshot = PrefetchSnapshot(AT, EXPIRES, {"available": [], "failed": None})
    async with uow_factory() as uow:
        conversation = await seed_conversation(uow)
        await uow.prefetch_snapshots.save(conversation.conversation_id, snapshot)
        await uow.commit()
    async with uow_factory() as uow:
        repo = uow.prefetch_snapshots
        assert await repo.load(conversation.conversation_id, now=AT) == snapshot
        assert await repo.load(conversation.conversation_id, now=EXPIRES) is None
        assert await repo.load(ConversationId(new_id()), now=AT) is None


async def test_invalidation_before_publish_survives_refresh_and_out_of_order_save(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        cid = (await seed_conversation(uow)).conversation_id
        await uow.prefetch_snapshots.invalidate(cid, frozenset({"changed"}))
        await uow.commit()

    fetched = AT + timedelta(seconds=1)
    async with uow_factory() as uow:
        await uow.prefetch_snapshots.save(
            cid, PrefetchSnapshot(fetched, EXPIRES, {"changed": 2, "unchanged": 3})
        )
        await uow.commit()
    async with uow_factory() as uow:
        await uow.prefetch_snapshots.save(
            cid, PrefetchSnapshot(AT, EXPIRES, {"changed": 4, "unchanged": 5})
        )
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.prefetch_snapshots.load(cid, now=fetched) == PrefetchSnapshot(
            fetched, EXPIRES, {"unchanged": 3}
        )
