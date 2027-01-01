"""Contract suite: `WaitRepository` (both backends): at most one open wait."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from engine.domain.traversal import TraversalId
from engine.domain.wait import TraversalWait, WaitKind
from engine.persistence.ports.errors import AlreadyExists
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, seed_traversal

type Factory = Callable[[], UnitOfWork]


def event_wait(traversal_id: TraversalId) -> TraversalWait:
    return TraversalWait(
        traversal_id=traversal_id,
        tenant_id=TENANT,
        node_id="await",
        kind=WaitKind.EVENT,
        opened_at=AT,
        event_source="source_a",
        event_key="ref-1",
        hint_sources=("hint_a", "hint_b"),
        deadline_at=AT + timedelta(minutes=16),
    )


async def test_open_get_close(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.waits.open(event_wait(seeded.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.waits.get_open(seeded.id) == event_wait(seeded.id)
        assert await uow.waits.close(seeded.id) is True
        assert await uow.waits.close(seeded.id) is False
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.waits.get_open(seeded.id) is None


async def test_second_open_wait_is_refused(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.waits.open(event_wait(seeded.id))
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(AlreadyExists):
            await uow.waits.open(event_wait(seeded.id))
