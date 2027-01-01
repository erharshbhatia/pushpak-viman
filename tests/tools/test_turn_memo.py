"""A READ repeated while one turn is handled is answered from that turn's result."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from pydantic import BaseModel, Field

from engine.bootstrap import build_tool_gateway
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import UuidV7Generator
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.graph.tools import OpClass, TargetEnvironment
from engine.nodes.fetch import FetchExecutor
from engine.nodes.results import Follow
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.uow import UnitOfWork
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.evidence_store import ToolCallEvidenceSink
from engine.tools.gateway import ToolGateway
from engine.tools.prefetch import PrefetchSnapshots
from engine.tools.redaction import REDACTED, PiiRedactor
from engine.tools.results import CallScope, Evidence, Failure, Provenance, Success
from engine.tools.sdk import (
    PII,
    Connector,
    Freshness,
    OperationContext,
    RawResponse,
    SnapshotRead,
    operation,
)
from engine.tools.turn_memo import TurnMemo
from tests.conftest import make_settings
from tests.nodes.support import NOW
from tests.nodes.test_tool_executors import FETCH, FakeTools, ctx_with
from tests.persistence.contracts.builders import new_id, seed_traversal


class Request(BaseModel):
    key: str


class Reply(BaseModel):
    value: int


class Counted(Connector):
    package = "counted"

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}
        self.value = 1
        self.fail = False

    def _reply(self, name: str) -> RawResponse:
        self.calls[name] = self.calls.get(name, 0) + 1
        return RawResponse(Reply(value=self.value))

    @operation(
        "counted.slow",
        op_class=OpClass.READ,
        request=Request,
        response=Reply,
        freshness=Freshness.SLOW,
    )
    async def slow(self, request: Request, context: OperationContext) -> RawResponse | ToolError:
        reply = self._reply("slow")
        return ToolError(ToolErrorCategory.NOT_FOUND) if self.fail else reply

    @operation(
        "counted.live",
        op_class=OpClass.READ,
        request=Request,
        response=Reply,
        freshness=Freshness.REALTIME,
    )
    async def live(self, request: Request, context: OperationContext) -> RawResponse:
        return self._reply("live")

    @operation(
        "counted.live_shared",
        op_class=OpClass.READ,
        request=Request,
        response=Reply,
        freshness=Freshness.REALTIME,
        turn_reuse=True,
    )
    async def live_shared(self, request: Request, context: OperationContext) -> RawResponse:
        return self._reply("live_shared")

    @operation(
        "counted.never",
        op_class=OpClass.READ,
        request=Request,
        response=Reply,
        freshness=Freshness.STATIC,
        turn_reuse=False,
    )
    async def never(self, request: Request, context: OperationContext) -> RawResponse:
        return self._reply("never")

    @operation(
        "counted.change",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=Request,
        response=Reply,
    )
    async def change(self, request: Request, context: OperationContext) -> RawResponse:
        self.value += 1
        return RawResponse(Reply(value=self.value))


def build(clock: FrozenClock, *, memo: TurnMemo | None) -> tuple[ToolGateway, Counted]:
    connector = Counted()
    gateway = ToolGateway([connector], clock=clock, target=TargetEnvironment.LOCAL, turn_memo=memo)
    return gateway, connector


def turn_scope() -> CallScope:
    return CallScope(turn_id=TurnId(new_id()))


async def test_a_read_repeated_in_one_turn_is_answered_without_a_call(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = build(frozen_clock, memo=TurnMemo())
    scope = turn_scope()
    first = await gateway.call("counted.slow", {"key": "a"}, scope)
    observed = frozen_clock.now()
    frozen_clock.advance(timedelta(seconds=2))
    again = await gateway.call("counted.slow", {"key": "a"}, scope)
    assert isinstance(first, Success)
    assert isinstance(again, Success)
    assert again.data == first.data == {"value": 1}
    assert not first.provenance.from_turn
    assert again.provenance.from_turn
    assert not again.provenance.from_prefetch
    assert again.provenance.observed_at == observed
    assert again.evidence.attempts == 0
    assert connector.calls == {"slow": 1}


async def test_another_request_another_turn_or_no_turn_calls_again(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = build(frozen_clock, memo=TurnMemo())
    scope = turn_scope()
    await gateway.call("counted.slow", {"key": "a"}, scope)
    await gateway.call("counted.slow", {"key": "b"}, scope)
    await gateway.call("counted.slow", {"key": "a"}, turn_scope())
    for _ in range(2):
        await gateway.call("counted.slow", {"key": "a"}, CallScope())
    assert connector.calls == {"slow": 5}


async def test_reuse_follows_freshness_unless_the_operation_says_otherwise(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = build(frozen_clock, memo=TurnMemo())
    scope = turn_scope()
    for name in ("counted.live", "counted.live_shared", "counted.never"):
        for _ in range(2):
            await gateway.call(name, {"key": "a"}, scope)
    assert connector.calls == {"live": 2, "live_shared": 1, "never": 2}


async def test_a_write_in_the_turn_empties_what_was_read_before_it(
    frozen_clock: FrozenClock,
) -> None:
    gateway, _ = build(frozen_clock, memo=TurnMemo())
    scope = turn_scope()
    other = turn_scope()
    await gateway.call("counted.slow", {"key": "a"}, scope)
    await gateway.call("counted.slow", {"key": "a"}, other)
    assert isinstance(await gateway.call("counted.change", {"key": "a"}, scope), Success)
    after = await gateway.call("counted.slow", {"key": "a"}, scope)
    assert isinstance(after, Success)
    assert after.data == {"value": 2}
    assert not after.provenance.from_turn
    untouched = await gateway.call("counted.slow", {"key": "a"}, other)
    assert isinstance(untouched, Success)
    assert untouched.provenance.from_turn


async def test_a_failed_read_is_not_remembered(frozen_clock: FrozenClock) -> None:
    gateway, connector = build(frozen_clock, memo=TurnMemo())
    scope = turn_scope()
    connector.fail = True
    assert isinstance(await gateway.call("counted.slow", {"key": "a"}, scope), Failure)
    connector.fail = False
    result = await gateway.call("counted.slow", {"key": "a"}, scope)
    assert isinstance(result, Success)
    assert not result.provenance.from_turn


async def test_a_local_fault_takes_precedence_over_a_remembered_result(
    frozen_clock: FrozenClock,
) -> None:
    memo = TurnMemo()
    gateway, _ = build(frozen_clock, memo=memo)
    scope = turn_scope()
    await gateway.call("counted.slow", {"key": "a"}, scope)
    faulty = ToolGateway(
        [Counted()],
        clock=frozen_clock,
        target=TargetEnvironment.LOCAL,
        turn_memo=memo,
        operation_fault=lambda *_: ToolError(ToolErrorCategory.TRANSIENT),
    )
    assert isinstance(await faulty.call("counted.slow", {"key": "a"}, scope), Failure)


async def test_without_a_memo_every_read_calls(frozen_clock: FrozenClock) -> None:
    gateway, connector = build(frozen_clock, memo=None)
    scope = turn_scope()
    for _ in range(2):
        await gateway.call("counted.slow", {"key": "a"}, scope)
    assert connector.calls == {"slow": 2}


KEY = (None, "t", "k")


def remember(memo: TurnMemo, turn: TurnId, at: datetime) -> None:
    memo.put(turn, KEY, 1, at=at, generation=memo.start(turn, now=at))


def test_the_memo_is_bounded_in_age_and_in_turns(frozen_clock: FrozenClock) -> None:
    memo = TurnMemo(max_turns=2, max_age=timedelta(seconds=10))
    turns = [TurnId(new_id()) for _ in range(3)]
    at = frozen_clock.now()
    for turn in turns:
        remember(memo, turn, at)
    assert memo.get(turns[0], KEY, now=at) is None
    assert memo.get(turns[2], KEY, now=at) is not None
    assert memo.get(turns[2], KEY, now=at + timedelta(seconds=10)) is None


def test_an_idle_turn_is_dropped_once_its_results_have_expired(frozen_clock: FrozenClock) -> None:
    memo = TurnMemo(max_age=timedelta(seconds=10))
    idle, busy = TurnId(new_id()), TurnId(new_id())
    at = frozen_clock.now()
    remember(memo, idle, at)
    remember(memo, busy, at + timedelta(seconds=10))
    assert len(memo) == 1
    assert memo.get(busy, KEY, now=at + timedelta(seconds=10)) is not None


def test_a_put_after_a_write_in_the_turn_is_not_kept(frozen_clock: FrozenClock) -> None:
    memo = TurnMemo()
    turn = TurnId(new_id())
    at = frozen_clock.now()
    generation = memo.start(turn, now=at)
    memo.forget(turn)
    memo.put(turn, KEY, 1, at=at, generation=generation)
    assert memo.get(turn, KEY, now=at) is None


def test_only_a_read_declares_turn_reuse() -> None:
    with pytest.raises(ValueError, match="only a READ"):

        class Wrong(Connector):
            package = "wrong"

            @operation(
                "wrong.change",
                op_class=OpClass.WRITE_IDEMPOTENT,
                request=Request,
                response=Reply,
                turn_reuse=True,
            )
            async def change(self, request: Request, context: OperationContext) -> RawResponse:
                return RawResponse(Reply(value=1))


class Personal(BaseModel):
    value: int
    mobile: str = Field(json_schema_extra=PII)


def from_section(request: BaseModel, section: JsonValue) -> JsonValue:
    return (
        section.get(request.key)
        if isinstance(request, Request) and isinstance(section, dict)
        else None
    )


class Gated(Connector):
    """Reads and a write that can be held open, to interleave them deterministically."""

    package = "gated"

    def __init__(self) -> None:
        self.value = 1
        self.reads = 0
        self.read_entered = asyncio.Event()
        self.write_entered = asyncio.Event()
        self.read_gate: asyncio.Event | None = None
        self.write_gate: asyncio.Event | None = None

    @operation(
        "gated.read",
        op_class=OpClass.READ,
        request=Request,
        response=Personal,
        freshness=Freshness.SLOW,
        snapshot_read=SnapshotRead("section", from_section),
    )
    async def read(self, request: Request, context: OperationContext) -> RawResponse:
        self.reads += 1
        seen = self.value
        self.read_entered.set()
        if self.read_gate is not None:
            await self.read_gate.wait()
        return RawResponse({"value": seen, "mobile": "5550000001"})

    @operation(
        "gated.write",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=Request,
        response=Reply,
    )
    async def write(self, request: Request, context: OperationContext) -> RawResponse:
        self.write_entered.set()
        if self.write_gate is not None:
            await self.write_gate.wait()
        self.value += 1
        return RawResponse({"value": self.value})


def gated(clock: FrozenClock, **kwargs: Any) -> tuple[ToolGateway, Gated]:
    connector = Gated()
    gateway = ToolGateway(
        [connector], clock=clock, target=TargetEnvironment.LOCAL, turn_memo=TurnMemo(), **kwargs
    )
    return gateway, connector


async def test_a_read_in_flight_across_a_write_is_not_remembered(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = gated(frozen_clock)
    scope = turn_scope()
    connector.read_gate = asyncio.Event()
    in_flight = asyncio.create_task(gateway.call("gated.read", {"key": "a"}, scope))
    await connector.read_entered.wait()
    assert isinstance(await gateway.call("gated.write", {"key": "a"}, scope), Success)
    connector.read_gate.set()
    before = await in_flight
    assert isinstance(before, Success)
    assert before.data == {"value": 1, "mobile": "5550000001"}
    after = await gateway.call("gated.read", {"key": "a"}, scope)
    assert isinstance(after, Success)
    assert not after.provenance.from_turn
    assert after.data == {"value": 2, "mobile": "5550000001"}
    assert connector.reads == 2


async def test_a_read_starting_while_a_write_is_in_flight_calls(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = gated(frozen_clock)
    scope = turn_scope()
    await gateway.call("gated.read", {"key": "a"}, scope)
    connector.write_gate = asyncio.Event()
    writing = asyncio.create_task(gateway.call("gated.write", {"key": "a"}, scope))
    await connector.write_entered.wait()
    during = await gateway.call("gated.read", {"key": "a"}, scope)
    assert isinstance(during, Success)
    assert not during.provenance.from_turn
    assert connector.reads == 2
    connector.write_gate.set()
    assert isinstance(await writing, Success)


async def test_the_same_request_for_another_case_in_the_turn_calls_again(
    frozen_clock: FrozenClock,
) -> None:
    gateway, connector = gated(frozen_clock)
    turn = TurnId(new_id())
    for case in (CaseId(new_id()), CaseId(new_id())):
        await gateway.call("gated.read", {"key": "a"}, CallScope(turn_id=turn, case_id=case))
    assert connector.reads == 2


@pytest.mark.parametrize(
    ("slot_max_age_s", "elapsed_s", "reused"),
    [(0.0, 0, False), (5.0, 5, False), (5.0, 4, True), (None, 60, True)],
)
async def test_a_reuse_respects_the_slots_max_age(
    frozen_clock: FrozenClock, slot_max_age_s: float | None, elapsed_s: int, reused: bool
) -> None:
    """A REALTIME slot (`ScopedTools` sets 0) never takes a remembered answer."""
    gateway, connector = gated(frozen_clock)
    turn = TurnId(new_id())
    scope = CallScope(turn_id=turn, prefetch_max_age_s=slot_max_age_s)
    await gateway.call("gated.read", {"key": "a"}, scope)
    frozen_clock.advance(timedelta(seconds=elapsed_s))
    again = await gateway.call("gated.read", {"key": "a"}, scope)
    assert isinstance(again, Success)
    assert again.provenance.from_turn is reused
    assert connector.reads == (1 if reused else 2)


async def test_evidence_of_a_reused_or_snapshot_answer_is_json_and_redacted(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        traversal = await seed_traversal(uow)
        await uow.commit()

    def factory() -> UnitOfWork:
        return MemoryUnitOfWork(store)

    conversation = ConversationId(new_id())
    snapshots = PrefetchSnapshots(factory)
    await snapshots.publish(
        conversation,
        "gated",
        {"section": {"s": {"value": 5, "mobile": "5550000002"}}},
        fetched_at=frozen_clock.now(),
        max_age=timedelta(minutes=1),
    )
    sink = ToolCallEvidenceSink(
        factory,
        ids=seeded_ids,
        tenant_id="default",
        redactor=PiiRedactor.for_operations(Gated.operation_specs()),
    )
    gateway, _ = gated(frozen_clock, evidence=sink, snapshots=snapshots)
    scope = CallScope(
        traversal_id=traversal.id,
        node_id="fetch",
        visit_seq=1,
        turn_id=TurnId(new_id()),
        conversation_id=conversation,
    )
    called = await gateway.call("gated.read", {"key": "a"}, scope)
    reused = await gateway.call("gated.read", {"key": "a"}, scope)
    served = await gateway.call(
        "gated.read", {"key": "s"}, replace(scope, allow_prefetch_data=True)
    )
    assert isinstance(called, Success)
    assert isinstance(reused, Success)
    assert reused.provenance.from_turn
    assert isinstance(served, Success)
    assert served.provenance.from_prefetch
    assert reused.evidence.response == {"value": 1, "mobile": "5550000001"}
    assert served.evidence.response == {"value": 5, "mobile": "5550000002"}
    async with factory() as reader:
        rows = (await reader.tool_calls.list_for_traversal(traversal.id, limit=10)).items
    assert [row.response for row in rows] == [
        {"value": 1, "mobile": REDACTED},
        {"value": 1, "mobile": REDACTED},
        {"value": 5, "mobile": REDACTED},
    ]
    assert [row.attempts for row in rows] == [1, 0, 0]


@pytest.mark.parametrize(("turn_reuse", "calls"), [(True, 1), (False, 2)])
async def test_the_setting_switches_reuse_off_for_the_built_gateway(
    frozen_clock: FrozenClock, turn_reuse: bool, calls: int
) -> None:
    settings = make_settings()
    settings = settings.model_copy(
        update={"tools": settings.tools.model_copy(update={"turn_reuse": turn_reuse})}
    )
    connector = Counted()
    gateway = build_tool_gateway(settings, clock=frozen_clock, connectors=[connector])
    scope = turn_scope()
    for _ in range(2):
        await gateway.call("counted.slow", {"key": "a"}, scope)
    assert connector.calls == {"slow": calls}


@pytest.mark.parametrize("from_turn", [True, False])
async def test_a_fact_from_a_reused_answer_keeps_when_it_was_observed(from_turn: bool) -> None:
    earlier = NOW - timedelta(seconds=30)
    read = Success(
        data={"price": 1},
        provenance=Provenance(
            tool="items.get", package="acme", observed_at=earlier, from_turn=from_turn
        ),
        evidence=Evidence(
            tool="items.get",
            package="acme",
            request={},
            response=None,
            status_code=None,
            attempts=0,
            started_at=NOW,
            finished_at=NOW,
        ),
        tool_call_id=new_id(),
    )
    tools = FakeTools(reads={"items.get": read, "items.extra": read})
    result = await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch"))
    assert isinstance(result, Follow)
    item = result.writes["ctx.item"]
    assert item is not None
    assert item.provenance.observed_at == (earlier if from_turn else NOW)
