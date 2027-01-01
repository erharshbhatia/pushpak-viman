"""Contract suite: `GraphRepository` (both backends)."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.graph_record import GraphStatus
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, published_graph

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


async def test_publish_new_version_returns_created(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        assert await uow.graphs.publish(published_graph()) == Created(published_graph())
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.graphs.get(TENANT, "survey", 1)
    assert loaded == published_graph()
    assert loaded is not None
    assert loaded.published_at == AT


async def test_publish_same_version_returns_the_stored_graph(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(checksum="first"))
        await uow.commit()
    async with uow_factory() as uow:
        result = await uow.graphs.publish(published_graph(checksum="second"))
    assert result == Existing(published_graph(checksum="first"))


async def test_get_unknown_version_returns_none(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        assert await uow.graphs.get(TENANT, "survey", 9) is None


async def test_list_published_pages_by_id_and_version(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id, version in (("b", 1), ("a", 2), ("a", 1), ("c", 1)):
            await uow.graphs.publish(published_graph(graph_id, version))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graphs.list_published(TENANT, limit=3)
        second = await uow.graphs.list_published(TENANT, limit=3, after=first.next_cursor)
        other = await uow.graphs.list_published("other-tenant", limit=3)
    assert [(g.graph_id, g.version) for g in first.items] == [("a", 1), ("a", 2), ("b", 1)]
    assert [(g.graph_id, g.version) for g in second.items] == [("c", 1)]
    assert second.next_cursor is None
    assert other.items == ()


async def test_builder_columns_round_trip(uow_factory: Factory) -> None:
    built = replace(
        published_graph(),
        layout={"nodes": {"a": {"x": 1, "y": 2}}},
        scenarios=({"name": "happy", "turns": ["hi"]},),
        note="Ask for the rating first",
    )
    async with uow_factory() as uow:
        await uow.graphs.publish(built)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.graphs.get(TENANT, "survey", 1) == built


async def test_next_version_is_one_for_a_new_graph_and_max_plus_one_otherwise(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        assert await uow.graphs.next_version(TENANT, "survey") == 1
        for version in (1, 2, 4):
            await uow.graphs.publish(published_graph(version=version))
        await uow.graphs.retire(TENANT, "survey", 4, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.graphs.next_version(TENANT, "survey") == 5
        assert await uow.graphs.next_version(TENANT, "other") == 1
        assert await uow.graphs.next_version("other-tenant", "survey") == 1


async def test_list_versions_pages_one_graph_in_version_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id, version in (("survey", 3), ("survey", 1), ("other", 1), ("survey", 2)):
            await uow.graphs.publish(published_graph(graph_id, version))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graphs.list_versions(TENANT, "survey", limit=2)
        second = await uow.graphs.list_versions(TENANT, "survey", limit=2, after=first.next_cursor)
    assert [g.version for g in first.items] == [1, 2]
    assert [g.version for g in second.items] == [3]
    assert second.next_cursor is None


async def test_retire_sets_status_and_columns(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph())
        await uow.commit()
    async with uow_factory() as uow:
        retired = await uow.graphs.retire(TENANT, "survey", 1, now=LATER, by="ops")
        await uow.commit()
    expected = replace(
        published_graph(), status=GraphStatus.RETIRED, retired_at=LATER, retired_by="ops"
    )
    assert retired == expected
    async with uow_factory() as uow:
        assert await uow.graphs.get(TENANT, "survey", 1) == expected


async def test_retire_refuses_missing_and_already_retired_versions(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.graphs.retire(TENANT, "survey", 1, now=AT, by="ops")
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph())
        await uow.graphs.retire(TENANT, "survey", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.graphs.retire(TENANT, "survey", 1, now=LATER, by="other")


async def test_list_resolvable_includes_retired_and_list_published_excludes_them(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        for graph_id, version in (("b", 1), ("a", 2), ("a", 1), ("c", 1)):
            await uow.graphs.publish(published_graph(graph_id, version))
        await uow.graphs.retire(TENANT, "a", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graphs.list_resolvable(TENANT, limit=3)
        second = await uow.graphs.list_resolvable(TENANT, limit=3, after=first.next_cursor)
        published = await uow.graphs.list_published(TENANT, limit=10)
    assert [(g.graph_id, g.version) for g in first.items] == [("a", 1), ("a", 2), ("b", 1)]
    assert first.items[0].status is GraphStatus.RETIRED
    assert [(g.graph_id, g.version) for g in second.items] == [("c", 1)]
    assert second.next_cursor is None
    assert [(g.graph_id, g.version) for g in published.items] == [("a", 2), ("b", 1), ("c", 1)]


async def test_published_and_resolvable_pages_use_code_point_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id in ("a_b", "a0", "a"):
            await uow.graphs.publish(published_graph(graph_id))
        await uow.commit()
    async with uow_factory() as uow:
        for listing in (uow.graphs.list_published, uow.graphs.list_resolvable):
            first = await listing(TENANT, limit=2)
            second = await listing(TENANT, limit=2, after=first.next_cursor)
            # "0" (0x30) sorts before "_" (0x5F); en_US.UTF-8 would put "a_b" first.
            assert [g.graph_id for g in first.items] == ["a", "a0"]
            assert [g.graph_id for g in second.items] == ["a_b"]
            assert second.next_cursor is None


async def test_list_resolvable_refs_lists_what_list_resolvable_does_without_specs(
    uow_factory: Factory,
) -> None:
    """A reload poll reads refs and checksums, then `get`s only new versions."""
    async with uow_factory() as uow:
        for graph_id, version in (("b", 1), ("a", 2), ("a", 1), ("c", 1)):
            await uow.graphs.publish(
                published_graph(graph_id, version, checksum=f"{graph_id}{version}")
            )
        await uow.graphs.retire(TENANT, "a", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graphs.list_resolvable_refs(TENANT, limit=3)
        second = await uow.graphs.list_resolvable_refs(TENANT, limit=3, after=first.next_cursor)
        full = await uow.graphs.list_resolvable(TENANT, limit=10)
        other = await uow.graphs.list_resolvable_refs("other-tenant", limit=3)
    refs = [*first.items, *second.items]
    assert [(r.graph_id, r.version, r.checksum) for r in refs] == [
        (g.graph_id, g.version, g.checksum) for g in full.items
    ]
    assert [(r.status, r.kind) for r in refs] == [(g.status, g.kind) for g in full.items]
    assert refs[0].status is GraphStatus.RETIRED
    assert second.next_cursor is None
    assert other.items == ()
