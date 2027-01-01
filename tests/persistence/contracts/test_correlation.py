"""Contract suite: `CorrelationRepository` (both backends): idempotent register, live lookup,
a traversal's live registrations, bounded expiry."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, seed_traversal

type Factory = Callable[[], UnitOfWork]


def correlation(traversal_id: TraversalId, key: str, *, hours: int = 1) -> Correlation:
    return Correlation(
        tenant_id=TENANT,
        source="provider_callback",
        correlation_key=key,
        traversal_id=traversal_id,
        node_id="create_order",
        registered_at=AT,
        expires_at=AT + timedelta(hours=hours),
    )


async def test_register_is_idempotent(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        other = await seed_traversal(uow)
        first = correlation(seeded.id, "ref-1")
        assert await uow.correlations.register(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.correlations.register(correlation(other.id, "ref-1")) == Existing(first)


async def test_lookup_only_finds_live_registrations(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        live = correlation(seeded.id, "ref-2")
        await uow.correlations.register(live)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.correlations.lookup(TENANT, "provider_callback", "ref-2", now=AT)
        assert found == live
        late = AT + timedelta(hours=1)
        assert await uow.correlations.lookup(TENANT, "provider_callback", "ref-2", now=late) is None
        assert await uow.correlations.lookup(TENANT, "other", "ref-2", now=AT) is None


async def test_expire_deletes_a_bounded_batch_of_expired_rows(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        for key, hours in (("a", 1), ("b", 2), ("c", 3), ("d", 10)):
            await uow.correlations.register(correlation(seeded.id, key, hours=hours))
        await uow.commit()
    now = AT + timedelta(hours=3)
    async with uow_factory() as uow:
        assert await uow.correlations.expire(now=now, limit=2) == 2
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.correlations.expire(now=now, limit=10) == 1
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.correlations.lookup(TENANT, "provider_callback", "d", now=now) is not None
        assert await uow.correlations.expire(now=now, limit=10) == 0


async def test_list_for_traversal_returns_its_live_registrations_oldest_first(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        other = await seed_traversal(uow)
        later = replace(correlation(seeded.id, "a"), registered_at=AT + timedelta(minutes=5))
        await uow.correlations.register(later)
        await uow.correlations.register(correlation(seeded.id, "b", hours=3))
        await uow.correlations.register(correlation(seeded.id, "c", hours=1))
        await uow.correlations.register(correlation(other.id, "d"))
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.correlations.list_for_traversal(seeded.id, now=AT, limit=10)
        assert [c.correlation_key for c in found] == ["b", "c", "a"]
        late = AT + timedelta(hours=2)
        found = await uow.correlations.list_for_traversal(seeded.id, now=late, limit=10)
        assert [c.correlation_key for c in found] == ["b"]
        assert len(await uow.correlations.list_for_traversal(seeded.id, now=AT, limit=1)) == 1


async def test_registering_an_expired_key_takes_it_over(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        first, second = await seed_traversal(uow), await seed_traversal(uow)
        await uow.correlations.register(correlation(first.id, "ref-1", hours=1))
        await uow.commit()
    later = AT + timedelta(hours=2)
    takeover = replace(
        correlation(second.id, "ref-1", hours=1),
        registered_at=later,
        expires_at=later + timedelta(hours=1),
    )
    async with uow_factory() as uow:
        assert await uow.correlations.register(takeover) == Created(takeover)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.correlations.lookup(TENANT, "provider_callback", "ref-1", now=later)
        assert found == takeover
        # A live row is still never taken over.
        third = await seed_traversal(uow)
        assert await uow.correlations.register(
            replace(takeover, traversal_id=third.id)
        ) == Existing(takeover)
