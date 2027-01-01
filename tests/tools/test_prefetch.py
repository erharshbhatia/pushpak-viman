from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import BaseModel

from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.values import JsonValue
from engine.graph.tools import OpClass, TargetEnvironment
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.gateway import ToolGateway
from engine.tools.prefetch import PrefetchSnapshots
from engine.tools.results import CallScope, Failure, Success
from engine.tools.sdk import (
    Connector,
    Freshness,
    OperationContext,
    RawResponse,
    SnapshotRead,
    operation,
)
from tests.persistence.contracts.builders import inbound_turn, new_id, seed_conversation


class Request(BaseModel):
    key: str


class Reply(BaseModel):
    value: int


def resolve(request: BaseModel, section: JsonValue) -> JsonValue:
    return (
        section.get(request.key)
        if isinstance(request, Request) and isinstance(section, dict)
        else None
    )


class SnapshotConnector(Connector):
    package = "example"

    @operation(
        "example.get",
        op_class=OpClass.READ,
        request=Request,
        response=Reply,
        freshness=Freshness.NEAR,
        snapshot_read=SnapshotRead("section", resolve),
    )
    async def get(self, request: Request, context: OperationContext) -> RawResponse:
        return RawResponse(Reply(value=12))

    @operation(
        "example.set",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=Request,
        response=Reply,
        invalidates_snapshot=("section",),
    )
    async def set(self, request: Request, context: OperationContext) -> RawResponse:
        return RawResponse(Reply(value=20))


@pytest.mark.parametrize(
    ("allow", "age", "ttl", "slot_ttl", "section", "expected"),
    [
        (True, 1, 120, None, {"x": {"value": 5}}, 5),
        (False, 1, 120, None, {"x": {"value": 5}}, 12),
        (True, 60, 120, None, {"x": {"value": 5}}, 12),
        (True, 1, 120, 1, {"x": {"value": 5}}, 12),
        (True, 1, 1, None, {"x": {"value": 5}}, 12),
        (True, 1, 120, None, {"other": {"value": 5}}, 12),
        (True, 1, 120, None, None, 12),
        (True, 1, 120, None, {"x": {"unexpected": 5}}, 12),
    ],
)
async def test_read_through_gates_and_validates_snapshot_results(
    frozen_clock: FrozenClock,
    allow: bool,
    age: int,
    ttl: int,
    slot_ttl: float | None,
    section: JsonValue,
    expected: int,
) -> None:
    store = MemoryStore()
    snapshots = PrefetchSnapshots(lambda: MemoryUnitOfWork(store))
    cid = ConversationId(new_id())
    fetched_at = frozen_clock.now()
    await snapshots.publish(
        cid, "example", {"section": section}, fetched_at=fetched_at, max_age=timedelta(seconds=ttl)
    )
    frozen_clock.advance(timedelta(seconds=age))
    # A different gateway and UoW instance see the published row.
    gateway = ToolGateway(
        [SnapshotConnector()],
        clock=frozen_clock,
        target=TargetEnvironment.LOCAL,
        snapshots=PrefetchSnapshots(lambda: MemoryUnitOfWork(store)),
    )
    scope = CallScope(conversation_id=cid, allow_prefetch_data=allow, prefetch_max_age_s=slot_ttl)
    result = await gateway.call("example.get", {"key": "x"}, scope)
    assert isinstance(result, Success)
    assert result.data == {"value": expected}
    assert result.evidence.attempts == (0 if expected == 5 else 1)
    assert result.provenance.from_prefetch == (expected == 5)
    assert result.provenance.observed_at == (fetched_at if expected == 5 else frozen_clock.now())


async def test_local_operation_fault_takes_precedence_over_a_snapshot(
    frozen_clock: FrozenClock,
) -> None:
    store = MemoryStore()
    snapshots = PrefetchSnapshots(lambda: MemoryUnitOfWork(store))
    cid = ConversationId(new_id())
    await snapshots.publish(
        cid,
        "example",
        {"section": {"x": {"value": 5}}},
        fetched_at=frozen_clock.now(),
        max_age=timedelta(minutes=1),
    )
    fault = ToolError(ToolErrorCategory.TRANSIENT)
    gateway = ToolGateway(
        [SnapshotConnector()],
        clock=frozen_clock,
        target=TargetEnvironment.LOCAL,
        snapshots=snapshots,
        operation_fault=lambda *_: fault,
    )
    scope = CallScope(conversation_id=cid, allow_prefetch_data=True)
    result = await gateway.call("example.get", {"key": "x"}, scope)
    assert isinstance(result, Failure)
    assert result.category == fault.category
    assert result.evidence.attempts == 1


async def test_turn_conversation_takes_precedence_and_writes_invalidate_it(
    frozen_clock: FrozenClock,
) -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        current = await seed_conversation(uow)
        turn = inbound_turn(current)
        await uow.turns.insert_inbound(turn)
        await uow.commit()
    snapshots = PrefetchSnapshots(lambda: MemoryUnitOfWork(store))
    origin = ConversationId(new_id())
    for cid, value in ((origin, 3), (current.conversation_id, 5)):
        await snapshots.publish(
            cid,
            "example",
            {"section": {"x": {"value": value}}, "independent": 1},
            fetched_at=frozen_clock.now(),
            max_age=timedelta(seconds=60),
        )
    scope = CallScope(conversation_id=origin, turn_id=turn.turn_id, allow_prefetch_data=True)
    gateway = ToolGateway(
        [SnapshotConnector()],
        clock=frozen_clock,
        target=TargetEnvironment.LOCAL,
        snapshots=snapshots,
    )

    result = await gateway.call("example.get", {"key": "x"}, scope)
    assert isinstance(result, Success)
    assert result.data == {"value": 5}
    write = await gateway.call(
        "example.set", {"key": "x"}, replace(scope, allow_prefetch_data=False)
    )
    assert isinstance(write, Success)
    assert write.data == {"value": 20}
    assert not write.provenance.from_prefetch
    result = await gateway.call("example.get", {"key": "x"}, scope)
    assert isinstance(result, Success)
    assert result.data == {"value": 12}
    remaining = await snapshots.load(scope, now=frozen_clock.now())
    assert remaining is not None
    assert remaining.sections == {"example:independent": 1}
    result = await gateway.call("example.get", {"key": "x"}, replace(scope, turn_id=None))
    assert isinstance(result, Success)
    assert result.data == {"value": 3}
