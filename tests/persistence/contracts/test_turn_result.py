"""Contract suite: `TurnResultRepository` (both backends): one saved outcome per turn."""

from collections.abc import Callable

from engine.domain.outcome import Completed, NeedInput, RenderedMessage, TurnResult
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def result(traversal_id: TraversalId, turn_id: TurnId, outcome_kind: str) -> TurnResult:
    message = RenderedMessage(response_id="thanks", text="Thanks")
    outcome = (
        Completed(status="COMPLETED", outcome="DONE", messages=(message,))
        if outcome_kind == "done"
        else NeedInput(node_id="ask", node_type="COLLECT", prompt=message, expires_at=AT)
    )
    return TurnResult(
        traversal_id=traversal_id,
        turn_id=turn_id,
        tenant_id=TENANT,
        outcome=outcome,
        recorded_at=AT,
    )


async def test_put_once_then_existing(uow_factory: Factory) -> None:
    turn_id = TurnId(new_id())
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        first = result(seeded.id, turn_id, "done")
        assert await uow.turn_results.put(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.turn_results.get(seeded.id, turn_id) == first
        again = await uow.turn_results.put(result(seeded.id, turn_id, "ask"))
        assert again == Existing(first)
        assert await uow.turn_results.get(seeded.id, TurnId(new_id())) is None


async def test_need_input_outcome_round_trips(uow_factory: Factory) -> None:
    turn_id = TurnId(new_id())
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        saved = result(seeded.id, turn_id, "ask")
        await uow.turn_results.put(saved)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.turn_results.get(seeded.id, turn_id) == saved
