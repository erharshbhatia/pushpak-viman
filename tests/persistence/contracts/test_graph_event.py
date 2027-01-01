"""Contract suite: `GraphEventRepository` (both backends): append-only, newest first."""

from collections.abc import Callable
from datetime import timedelta

from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id

type Factory = Callable[[], UnitOfWork]


def event(
    kind: GraphEventKind, *, minutes: int, graph_id: str = "survey", version: int | None = None
) -> GraphEvent:
    return GraphEvent(
        event_id=new_id(),
        tenant_id=TENANT,
        graph_id=graph_id,
        version=version,
        kind=kind,
        actor="alice",
        at=AT + timedelta(minutes=minutes),
        details={"revision": minutes},
    )


async def test_append_returns_created_then_existing(uow_factory: Factory) -> None:
    created = event(GraphEventKind.DRAFT_CREATED, minutes=0)
    async with uow_factory() as uow:
        assert await uow.graph_events.append(created) == Created(created)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.graph_events.append(created) == Existing(created)


async def test_list_for_pages_one_graph_newest_first(uow_factory: Factory) -> None:
    saved = event(GraphEventKind.DRAFT_SAVED, minutes=1)
    published = event(GraphEventKind.PUBLISHED, minutes=2, version=1)
    activated = event(GraphEventKind.ACTIVATED, minutes=3, version=1)
    elsewhere = event(GraphEventKind.IMPORTED, minutes=4, graph_id="other", version=1)
    async with uow_factory() as uow:
        for appended in (published, saved, elsewhere, activated):
            await uow.graph_events.append(appended)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graph_events.list_for(TENANT, "survey", limit=2)
        second = await uow.graph_events.list_for(TENANT, "survey", limit=2, after=first.next_cursor)
        other_tenant = await uow.graph_events.list_for("other-tenant", "survey", limit=2)
    assert first.items == (activated, published)
    assert second.items == (saved,)
    assert second.next_cursor is None
    assert other_tenant.items == ()


async def test_list_for_breaks_ties_on_the_same_instant_by_event_id(uow_factory: Factory) -> None:
    same = [event(GraphEventKind.DRAFT_SAVED, minutes=1) for _ in range(3)]
    async with uow_factory() as uow:
        for appended in same:
            await uow.graph_events.append(appended)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.graph_events.list_for(TENANT, "survey", limit=2)
        second = await uow.graph_events.list_for(TENANT, "survey", limit=2, after=first.next_cursor)
    newest_first = sorted(same, key=lambda e: e.event_id, reverse=True)
    assert first.items + second.items == tuple(newest_first)
    assert second.next_cursor is None
