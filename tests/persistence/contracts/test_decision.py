"""Contract suite: `DecisionRepository` (both backends)."""

from collections.abc import Callable

from engine.domain.decision import Decision
from engine.domain.traversal import TraversalId
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def decision(traversal_id: TraversalId, seq: int, *, unknown: bool = False) -> Decision:
    return Decision(
        decision_id=new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        visit_seq=seq,
        node_id="triage",
        graph_id="survey",
        graph_version=1,
        policy_id="lockout",
        matched_rule=None if unknown else "L3_OPEN",
        is_unknown=unknown,
        inputs={"ctx.count": 2},
        outcome={"locked": unknown},
        decided_at=AT,
        reason_codes=("R1",) if unknown else (),
    )


async def test_record_and_list_in_visit_order_with_pages(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        later, earlier, unknown = (
            decision(seeded.id, 5),
            decision(seeded.id, 2),
            decision(seeded.id, 9, unknown=True),
        )
        for item in (later, earlier, unknown):
            await uow.decisions.record(item)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.decisions.list_for_traversal(seeded.id, limit=2)
        second = await uow.decisions.list_for_traversal(seeded.id, limit=2, after=first.next_cursor)
        other = await uow.decisions.list_for_traversal(TraversalId(new_id()), limit=2)
    assert list(first.items) == [earlier, later]
    assert list(second.items) == [unknown]
    assert second.next_cursor is None
    assert other.items == ()
