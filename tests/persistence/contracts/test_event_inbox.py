"""Contract suite: `EventInboxRepository` (both backends): dedupe on (tenant, source, event id),
unmatched lookup by key, deliver once, TTL expiry, the operators' expired list."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.inbox import EventKind, InboxEvent, InboxStatus
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, DECIMAL, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]
TTL = timedelta(hours=24)


def event(
    event_id: str, *, key: str = "ref-1", source: str = "source_a", seconds: int = 0
) -> InboxEvent:
    received = AT + timedelta(seconds=seconds)
    return InboxEvent(
        inbox_id=new_id(),
        tenant_id=TENANT,
        source=source,
        event_id=event_id,
        kind=EventKind.AUTHORITATIVE,
        correlation_key=key,
        status=InboxStatus.UNMATCHED,
        payload={"status": "DONE", "amount": DECIMAL, "at": AT, "items": [1, "two"]},
        received_at=received,
        expires_at=received + TTL,
    )


async def test_store_dedupes_on_source_and_event_id(uow_factory: Factory) -> None:
    first = event("e-1")
    async with uow_factory() as uow:
        assert await uow.event_inbox.store(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.event_inbox.store(event("e-1")) == Existing(first)
        other_source = event("e-1", source="source_b")
        assert await uow.event_inbox.store(other_source) == Created(other_source)
        assert await uow.event_inbox.get(first.inbox_id) == first
        assert await uow.event_inbox.get(new_id()) is None


async def test_unmatched_by_key_then_matched_once(uow_factory: Factory) -> None:
    late, early, other = event("b", seconds=5), event("a", seconds=1), event("c", key="ref-2")
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        for e in (late, early, other):
            await uow.event_inbox.store(e)
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.event_inbox.list_unmatched_by_key(
            TENANT, source="source_a", correlation_key="ref-1", limit=10
        )
        assert found == [early, late]
        assert await uow.event_inbox.list_unmatched_by_key(
            TENANT, source="source_a", correlation_key="ref-1", limit=1
        ) == [early]
        matched = await uow.event_inbox.mark_matched(early.inbox_id, traversal_id=seeded.id, now=AT)
        await uow.commit()
    assert matched == replace(
        early, status=InboxStatus.MATCHED, traversal_id=seeded.id, matched_at=AT
    )
    async with uow_factory() as uow:
        assert await uow.event_inbox.list_unmatched_by_key(
            TENANT, source="source_a", correlation_key="ref-1", limit=10
        ) == [late]
        with pytest.raises(ConcurrencyConflict):
            await uow.event_inbox.mark_matched(early.inbox_id, traversal_id=seeded.id, now=AT)
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.event_inbox.mark_matched(new_id(), traversal_id=seeded.id, now=AT)


async def test_expire_unmatched_moves_due_events_to_the_expired_list(
    uow_factory: Factory,
) -> None:
    old, fresh = event("old"), event("fresh", seconds=3600)
    async with uow_factory() as uow:
        await uow.event_inbox.store(old)
        await uow.event_inbox.store(fresh)
        await uow.commit()
    async with uow_factory() as uow:
        assert (
            await uow.event_inbox.expire_unmatched(now=AT + TTL - timedelta(seconds=1), limit=10)
            == []
        )
        expired = await uow.event_inbox.expire_unmatched(now=AT + TTL, limit=10)
        await uow.commit()
    assert expired == [replace(old, status=InboxStatus.EXPIRED)]
    async with uow_factory() as uow:
        assert await uow.event_inbox.list_expired(TENANT, limit=10) == expired
        assert await uow.event_inbox.list_unmatched_by_key(
            TENANT, source="source_a", correlation_key="ref-1", limit=10
        ) == [fresh]
        with pytest.raises(ConcurrencyConflict):
            await uow.event_inbox.mark_matched(old.inbox_id, traversal_id=new_id(), now=AT)
        assert await uow.event_inbox.list_expired("other-tenant", limit=10) == []


async def test_expire_unmatched_respects_limit(uow_factory: Factory) -> None:
    events = [event(f"e-{i}", seconds=i) for i in range(3)]
    async with uow_factory() as uow:
        for e in events:
            await uow.event_inbox.store(e)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.event_inbox.expire_unmatched(now=AT + TTL * 2, limit=2)
        await uow.commit()
    assert [e.event_id for e in first] == ["e-0", "e-1"]


async def test_lock_key_serializes_one_key(uow_factory: Factory, backend: object) -> None:
    """Intake and early-event delivery take this lock before looking at a key.
    Postgres waits for the holder; the memory twin reports a conflict instead."""
    from tests.persistence.contracts.conftest import ContractBackend

    assert isinstance(backend, ContractBackend)
    async with uow_factory() as holder:
        await holder.event_inbox.lock_key(TENANT, correlation_source="src", key="k1")
        async with uow_factory() as other:
            await other.event_inbox.lock_key(TENANT, correlation_source="src", key="k2")
            if backend.kind == "memory":
                with pytest.raises(ConcurrencyConflict):
                    await other.event_inbox.lock_key(TENANT, correlation_source="src", key="k1")
        await holder.commit()
    async with uow_factory() as after:
        await after.event_inbox.lock_key(TENANT, correlation_source="src", key="k1")
