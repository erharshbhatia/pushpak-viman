"""Contract suite: `NodeVisitRepository` (both backends): append-only, never twice."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.traversal import TraversalId
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.ports.errors import AlreadyExists
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, seed_traversal

type Factory = Callable[[], UnitOfWork]


def visit(traversal_id: TraversalId, seq: int, status: VisitStatus) -> NodeVisit:
    followed = status is VisitStatus.COMPLETED
    return NodeVisit(
        traversal_id=traversal_id,
        visit_seq=seq,
        tenant_id=TENANT,
        frame_depth=0,
        graph_id="survey",
        graph_version=1,
        node_id=f"n{seq}",
        node_type="SET",
        status=status,
        edge_label="next" if followed else None,
        to_node_id=f"n{seq + 1}" if followed else None,
        result={"writes": {"x": 1}, "nested": [True, None, "s"]},
        started_at=AT,
        ended_at=AT + timedelta(milliseconds=5),
    )


async def test_append_and_list_in_order_with_pages(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        for seq in (2, 1, 3):
            await uow.node_visits.append(visit(seeded.id, seq, VisitStatus.COMPLETED))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.node_visits.list_for_traversal(seeded.id, limit=2)
        second = await uow.node_visits.list_for_traversal(
            seeded.id, limit=2, after=first.next_cursor
        )
    assert [v.visit_seq for v in first.items] == [1, 2]
    assert [v.visit_seq for v in second.items] == [3]
    assert second.next_cursor is None
    assert first.items[0] == visit(seeded.id, 1, VisitStatus.COMPLETED)


async def test_a_visit_is_never_recorded_twice(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.node_visits.append(visit(seeded.id, 1, VisitStatus.COMPLETED))
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(AlreadyExists):
            await uow.node_visits.append(visit(seeded.id, 1, VisitStatus.YIELDED))


async def test_last_completed_skips_yielded_visits(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        assert await uow.node_visits.last_completed(seeded.id) is None
        await uow.node_visits.append(visit(seeded.id, 1, VisitStatus.COMPLETED))
        await uow.node_visits.append(visit(seeded.id, 2, VisitStatus.COMPLETED))
        await uow.node_visits.append(visit(seeded.id, 3, VisitStatus.YIELDED))
        await uow.commit()
    async with uow_factory() as uow:
        last = await uow.node_visits.last_completed(seeded.id)
    assert last is not None
    assert last.visit_seq == 2


async def test_completed_visits_of_types_across_traversals_newest_first(
    uow_factory: Factory,
) -> None:
    """The values a customer gave earlier are read from these visits."""

    def typed(
        traversal_id: TraversalId, seq: int, node_type: str, status: VisitStatus, ms: int
    ) -> NodeVisit:
        base = visit(traversal_id, seq, status)
        return replace(
            base,
            node_type=node_type,
            started_at=AT + timedelta(milliseconds=ms),
            ended_at=AT + timedelta(milliseconds=ms + 1),
        )

    async with uow_factory() as uow:
        first = await seed_traversal(uow)
        second = await seed_traversal(uow)
        other = await seed_traversal(uow)
        await uow.node_visits.append(typed(first.id, 1, "COLLECT", VisitStatus.COMPLETED, 10))
        await uow.node_visits.append(typed(first.id, 2, "CHOOSE", VisitStatus.COMPLETED, 20))
        await uow.node_visits.append(typed(first.id, 3, "COLLECT", VisitStatus.YIELDED, 30))
        await uow.node_visits.append(typed(second.id, 1, "SET", VisitStatus.COMPLETED, 40))
        await uow.node_visits.append(typed(second.id, 2, "COLLECT", VisitStatus.COMPLETED, 50))
        await uow.node_visits.append(typed(other.id, 1, "COLLECT", VisitStatus.COMPLETED, 60))
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.node_visits.list_completed_of_types(
            [first.id, second.id], node_types=("COLLECT", "SET"), limit=10
        )
        capped = await uow.node_visits.list_completed_of_types(
            [first.id, second.id], node_types=("COLLECT", "SET"), limit=2
        )
        none = await uow.node_visits.list_completed_of_types([], node_types=("COLLECT",), limit=10)
    assert [(v.traversal_id, v.visit_seq) for v in found] == [
        (second.id, 2),
        (second.id, 1),
        (first.id, 1),
    ]
    assert [(v.traversal_id, v.visit_seq) for v in capped] == [(second.id, 2), (second.id, 1)]
    assert found[0].result == {"writes": {"x": 1}, "nested": [True, None, "s"]}
    assert none == []
