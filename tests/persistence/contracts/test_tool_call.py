"""Contract suite: `ToolCallRepository` (both backends): idempotent begin, guarded settles,
evidence round trip, pagination (ACT protocol)."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from engine.domain.tool_call import ToolCallOutcome, ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalId
from engine.domain.values import encode_value
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def pending(traversal_id: TraversalId, key: str, *, visit_seq: int = 1) -> ToolCallRecord:
    return ToolCallRecord(
        tool_call_id=new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        visit_seq=visit_seq,
        node_id="create_order",
        operation="orders.create",
        op_class=ToolOpClass.WRITE_RECONCILABLE,
        idempotency_key=key,
        status=ToolCallStatus.PENDING,
        request={"item": "i-1", "quantity": 2},
        started_at=AT,
    )


def read_call(traversal_id: TraversalId, *, visit_seq: int) -> ToolCallRecord:
    return ToolCallRecord(
        tool_call_id=new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        visit_seq=visit_seq,
        node_id="fetch",
        operation="items.get",
        op_class=ToolOpClass.READ,
        idempotency_key=None,
        status=ToolCallStatus.CONFIRMED,
        request={"item": "i-1"},
        response={"raw": True},
        result=encode_value({"price": Decimal("1.50")}),
        attempts=1,
        latency_ms=12,
        started_at=AT,
        completed_at=AT + timedelta(milliseconds=12),
    )


CONFIRMED = ToolCallOutcome(
    completed_at=AT + timedelta(seconds=1),
    response={"status": "ok", "data": {"ref": "R-1"}},
    result=encode_value({"ref": "R-1", "amount": Decimal("10.00")}),
    downstream_ref="R-1",
    latency_ms=900,
)


async def test_begin_is_idempotent_on_tenant_and_key(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        first = pending(seeded.id, "k-1")
        assert await uow.tool_calls.begin(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tool_calls.begin(pending(seeded.id, "k-1")) == Existing(first)
        assert await uow.tool_calls.get_by_key(TENANT, "k-1") == first
        assert await uow.tool_calls.get_by_key("other-tenant", "k-1") is None
        assert await uow.tool_calls.get(first.tool_call_id) == first


async def test_confirm_stores_result_and_is_final(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        call = pending(seeded.id, "k-2")
        await uow.tool_calls.begin(call)
        confirmed = await uow.tool_calls.mark_confirmed(call.tool_call_id, CONFIRMED)
        await uow.commit()
    assert confirmed.status is ToolCallStatus.CONFIRMED
    assert confirmed.attempts == 1
    assert confirmed.downstream_ref == "R-1"
    assert confirmed.reconciled_at is None
    async with uow_factory() as uow:
        assert await uow.tool_calls.get(call.tool_call_id) == confirmed
        with pytest.raises(ConcurrencyConflict):
            await uow.tool_calls.mark_unknown(call.tool_call_id, CONFIRMED)
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.tool_calls.mark_confirmed(new_id(), CONFIRMED)


async def test_unknown_can_be_reconciled_once(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        call = pending(seeded.id, "k-3")
        await uow.tool_calls.begin(call)
        unknown = await uow.tool_calls.mark_unknown(
            call.tool_call_id,
            ToolCallOutcome(completed_at=AT, error_category="UNKNOWN_OUTCOME", latency_ms=5000),
        )
        await uow.commit()
    assert unknown.status is ToolCallStatus.UNKNOWN
    assert unknown.completed_at == AT
    async with uow_factory() as uow:
        still = await uow.tool_calls.mark_unknown(
            call.tool_call_id,
            ToolCallOutcome(completed_at=AT, error_category="TRANSIENT", reconciled=True),
        )
        failed = await uow.tool_calls.mark_failed(
            call.tool_call_id,
            ToolCallOutcome(
                completed_at=AT + timedelta(seconds=2),
                error_category="NOT_FOUND",
                business_reason="NOT_FOUND",
                reconciled=True,
            ),
        )
        await uow.commit()
    assert still.status is ToolCallStatus.UNKNOWN
    assert failed.status is ToolCallStatus.FAILED
    assert failed.attempts == 3
    assert failed.reconciled_at == AT + timedelta(seconds=2)
    async with uow_factory() as uow:
        assert await uow.tool_calls.get(call.tool_call_id) == failed


async def test_failed_needs_a_category(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        call = pending(seeded.id, "k-4")
        await uow.tool_calls.begin(call)
        with pytest.raises(ValueError, match="category"):
            await uow.tool_calls.mark_failed(call.tool_call_id, ToolCallOutcome(completed_at=AT))


async def test_list_for_traversal_pages_in_call_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        other = await seed_traversal(uow)
        calls = [read_call(seeded.id, visit_seq=seq) for seq in (2, 1, 3)]
        for call in calls:
            await uow.tool_calls.record(call)
        await uow.tool_calls.record(read_call(other.id, visit_seq=1))
        write = pending(seeded.id, "k-5", visit_seq=3)
        await uow.tool_calls.begin(write)
        await uow.commit()
    expected = sorted([*calls, write], key=lambda c: (c.visit_seq, c.tool_call_id))
    async with uow_factory() as uow:
        first = await uow.tool_calls.list_for_traversal(seeded.id, limit=3)
        assert first.items == tuple(expected[:3])
        assert first.next_cursor is not None
        rest = await uow.tool_calls.list_for_traversal(seeded.id, limit=3, after=first.next_cursor)
        assert rest.items == tuple(expected[3:])
        assert rest.next_cursor is None


async def test_record_round_trips_read_evidence(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        call = read_call(seeded.id, visit_seq=1)
        await uow.tool_calls.record(call)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tool_calls.get(call.tool_call_id) == call
        with pytest.raises(ValueError, match="begin"):
            await uow.tool_calls.record(replace(call, idempotency_key="k"))
