"""Contract suite: `ModelCallRepository` (both backends).

Conversation-owned rows are not stored here: `model_call.conversation_id` gets its foreign
key in 0009_dialogue, whose suite seeds a conversation first.
"""

from collections.abc import Callable
from uuid import UUID

from engine.domain.model_call import ModelCall, ModelPurpose
from engine.domain.traversal import TraversalId
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def model_call(traversal_id: UUID, seq: int | None, *, call_id: UUID | None = None) -> ModelCall:
    return ModelCall(
        model_call_id=call_id or new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        visit_seq=seq,
        purpose=ModelPurpose.EXTRACT,
        tier="understanding",
        model="gemini-test-model",
        prompt_ref="survey@1:read_answer",
        input_tokens=120,
        output_tokens=30,
        cache_read_tokens=64,
        cache_write_tokens=0,
        latency_ms=850,
        stop_reason="STOP",
        request={"prompt_ref": "survey@1:read_answer", "parts": [{"kind": "text", "chars": 42}]},
        response={"output_fields": ["confidence", "kind"], "repaired": False, "attempts": 1},
        created_at=AT,
    )


async def test_record_round_trips_every_field(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        call = model_call(seeded.id, 3)
        await uow.model_calls.record(call)
        await uow.commit()
    async with uow_factory() as uow:
        page = await uow.model_calls.list_for_traversal(seeded.id, limit=10)
    assert page.items == (call,)
    assert page.next_cursor is None


async def test_list_in_visit_order_with_pages(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        other = await seed_traversal(uow)
        later, earlier, no_visit = (
            model_call(seeded.id, 7),
            model_call(seeded.id, 2),
            model_call(seeded.id, None),
        )
        same_visit = model_call(seeded.id, 7)
        for item in (later, same_visit, earlier, no_visit, model_call(other.id, 1)):
            await uow.model_calls.record(item)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.model_calls.list_for_traversal(seeded.id, limit=2)
        second = await uow.model_calls.list_for_traversal(
            seeded.id, limit=2, after=first.next_cursor
        )
        unknown = await uow.model_calls.list_for_traversal(TraversalId(new_id()), limit=2)
    assert list(first.items) == [no_visit, earlier]
    assert list(second.items) == sorted([later, same_visit], key=lambda c: c.model_call_id)
    assert second.next_cursor is None
    assert unknown.items == ()


async def test_rolled_back_record_is_not_stored(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.commit()
    async with uow_factory() as uow:
        await uow.model_calls.record(model_call(seeded.id, 1))
        await uow.rollback()
    async with uow_factory() as uow:
        page = await uow.model_calls.list_for_traversal(seeded.id, limit=10)
    assert page.items == ()
