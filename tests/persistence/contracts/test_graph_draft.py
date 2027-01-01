"""Contract suite: `GraphDraftRepository` (both backends): one draft per graph id,
optimistic revisions, keyset pages."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.graph_record import GraphKindName
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, graph_draft

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


async def test_create_returns_created_then_existing(uow_factory: Factory) -> None:
    draft = graph_draft()
    async with uow_factory() as uow:
        assert await uow.graph_drafts.create(draft) == Created(draft)
        await uow.commit()
    async with uow_factory() as uow:
        other = replace(draft, spec={"changed": True}, created_by="bob")
        assert await uow.graph_drafts.create(other) == Existing(draft)
        assert await uow.graph_drafts.get(TENANT, draft.graph_id) == draft
        assert await uow.graph_drafts.get("other-tenant", draft.graph_id) is None


async def test_save_at_expected_revision_bumps_revision_and_keeps_creation(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        await uow.graph_drafts.create(graph_draft())
        await uow.commit()
    edited = replace(
        graph_draft(),
        kind=GraphKindName.SUBGRAPH,
        base_version=3,
        spec={"graph": {"id": "survey"}, "nodes": {"end": {"type": "COMPLETE"}}},
        layout=None,
        scenarios=(),
        created_at=LATER,
        created_by="mallory",
        updated_at=LATER,
        updated_by="bob",
    )
    async with uow_factory() as uow:
        saved = await uow.graph_drafts.save(edited, expected_revision=1)
        await uow.commit()
    expected = replace(edited, revision=2, created_at=AT, created_by="alice")
    assert saved == expected
    async with uow_factory() as uow:
        assert await uow.graph_drafts.get(TENANT, "survey") == expected


async def test_save_with_stale_revision_raises_conflict(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graph_drafts.create(graph_draft())
        await uow.graph_drafts.save(graph_draft(), expected_revision=1)
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.graph_drafts.save(graph_draft(), expected_revision=1)
    async with uow_factory() as uow:
        stored = await uow.graph_drafts.get(TENANT, "survey")
    assert stored is not None
    assert stored.revision == 2


async def test_save_of_missing_draft_raises_not_found(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.graph_drafts.save(graph_draft(), expected_revision=1)


async def test_delete_checks_revision_when_given(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graph_drafts.create(graph_draft("a"))
        await uow.graph_drafts.create(graph_draft("b"))
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.graph_drafts.delete(TENANT, "a", expected_revision=7)
    async with uow_factory() as uow:
        deleted = await uow.graph_drafts.delete(TENANT, "a", expected_revision=1)
        await uow.graph_drafts.delete(TENANT, "b")
        await uow.commit()
    assert deleted == graph_draft("a")  # returned as it was (publish compares its generation)
    async with uow_factory() as uow:
        assert await uow.graph_drafts.get(TENANT, "a") is None
        assert await uow.graph_drafts.get(TENANT, "b") is None
        with pytest.raises(NotFound):
            await uow.graph_drafts.delete(TENANT, "a")


async def test_list_drafts_pages_by_graph_id(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id in ("c", "a", "b"):
            await uow.graph_drafts.create(graph_draft(graph_id))
        await uow.graph_drafts.create(replace(graph_draft("z"), tenant_id="other-tenant"))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graph_drafts.list_drafts(TENANT, limit=2)
        second = await uow.graph_drafts.list_drafts(TENANT, limit=2, after=first.next_cursor)
    assert [d.graph_id for d in first.items] == ["a", "b"]
    assert [d.graph_id for d in second.items] == ["c"]
    assert second.next_cursor is None


async def test_concurrent_saves_at_the_same_revision_one_wins(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graph_drafts.create(graph_draft())
        await uow.commit()
    mine = replace(graph_draft(), spec={"by": "alice"}, updated_by="alice", updated_at=LATER)
    theirs = replace(graph_draft(), spec={"by": "bob"}, updated_by="bob", updated_at=LATER)
    async with uow_factory() as first, uow_factory() as second:
        await first.graph_drafts.save(mine, expected_revision=1)
        # Postgres blocks the second UPDATE on the row lock, then finds revision 2.
        racing = asyncio.create_task(second.graph_drafts.save(theirs, expected_revision=1))
        await asyncio.sleep(0.2)
        await first.commit()
        with pytest.raises(ConcurrencyConflict):
            await racing
    async with uow_factory() as uow:
        stored = await uow.graph_drafts.get(TENANT, "survey")
    assert stored is not None
    assert (stored.revision, stored.updated_by) == (2, "alice")


async def test_list_drafts_pages_in_code_point_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id in ("a_b", "a0", "a"):
            await uow.graph_drafts.create(graph_draft(graph_id))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graph_drafts.list_drafts(TENANT, limit=2)
        second = await uow.graph_drafts.list_drafts(TENANT, limit=2, after=first.next_cursor)
    assert [d.graph_id for d in first.items] == ["a", "a0"]
    assert [d.graph_id for d in second.items] == ["a_b"]
