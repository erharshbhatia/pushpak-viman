"""`FETCH` and `ACT` executors with a real `NodeContext` and a scripted tool scope. The last tests run FETCH through the real gateway to check
that expression values reach the operation's request model with the right types."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from engine.domain.clock import FrozenClock
from engine.domain.facts import Fact
from engine.expr.unknown import Value
from engine.graph.compiled import CompiledGraph
from engine.graph.tools import Callback, OpClass, TargetEnvironment
from engine.nodes.act import ActExecutor
from engine.nodes.fetch import FetchExecutor
from engine.nodes.ports import ScopedToolGateway
from engine.nodes.results import Fail, Follow
from engine.runtime.context import WalkerNodeContext
from engine.runtime.services import VisitScope
from engine.tools.errors import ToolErrorCategory
from engine.tools.gateway import ToolGateway
from engine.tools.results import (
    ActOutcome,
    ActStatus,
    CallScope,
    Correlated,
    Evidence,
    Failure,
    Provenance,
    Success,
    ToolResult,
)
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, RawResponse, operation
from tests.nodes.support import NOW, ROOT_HEADER, SERVICES, compile_graph, context, fact

CALL_ID = UUID(int=7)
WRITE_ID = UUID(int=8)

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  item:   {type: map, source: ENTERPRISE}
  extra:  {type: map, source: ENTERPRISE}
  order:  {type: map, source: ENTERPRISE}
  id:     {type: string, source: CUSTOMER}
entry: fetch
nodes:
  fetch:
    type: FETCH
    calls:
      item:  {tool: items.get, input: {item_id: ctx.id, missing: ctx.nothing}, save_as: ctx.item}
      extra: {tool: items.extra, input: {item_id: ctx.id}, save_as: ctx.extra, optional: true}
    deadline: 3s
    edges: {next: order, business_error.NOT_FOUND: fetch, error: order}
  order:
    type: ACT
    tool: orders.create
    input: {item_id: ctx.id, quantity: 2}
    idempotency_key: "'order:' + ctx.id"
    correlate: {source: provider, key: "result.ref"}
    save_as: ctx.order
    timeout: 5s
    edges: {confirmed: fetch, failed: fetch, unknown: fetch}
"""
)
IDS = {"id": fact("i-1")}


def evidence(tool: str) -> Evidence:
    return Evidence(
        tool=tool,
        package="acme",
        request={},
        response=None,
        status_code=None,
        attempts=1,
        started_at=NOW,
        finished_at=NOW,
    )


def success(tool: str, data: Value) -> Success:
    return Success(
        data=data,
        provenance=Provenance(tool=tool, package="acme", observed_at=NOW),
        evidence=evidence(tool),
        tool_call_id=CALL_ID,
    )


def failure(tool: str, category: ToolErrorCategory, reason: str | None = None) -> Failure:
    return Failure(
        category=category,
        business_reason=reason,
        retryable=False,
        message="",
        evidence=evidence(tool),
        tool_call_id=CALL_ID,
    )


@dataclass
class FakeTools:
    """A scripted `ScopedToolGateway` (tools are not models, so a fake is allowed here)."""

    reads: dict[str, ToolResult] = field(default_factory=dict)
    write: ActOutcome | None = None
    calls: list[tuple[str, Mapping[str, object], datetime | None]] = field(default_factory=list)
    acts: list[tuple[str, Mapping[str, object], str, datetime | None]] = field(default_factory=list)
    correlations: list[tuple[str, str]] = field(default_factory=list)
    declared: tuple[Callback, ...] = ()
    """The status updates `orders.create` declares."""

    @property
    def tools(self) -> frozenset[str]:
        return frozenset(self.reads) | {"orders.create"}

    async def call(
        self, name: str, request: Mapping[str, object], *, deadline: datetime | None = None
    ) -> ToolResult:
        self.calls.append((name, dict(request), deadline))
        return self.reads[name]

    async def act(
        self,
        name: str,
        request: Mapping[str, object],
        *,
        idempotency_key: str,
        deadline: datetime | None = None,
    ) -> ActOutcome:
        self.acts.append((name, dict(request), idempotency_key, deadline))
        assert self.write is not None
        return self.write

    async def correlate(self, *, source: str, key: str) -> Correlated:
        self.correlations.append((source, key))
        return Correlated(created=True)

    def callbacks(self, name: str) -> tuple[Callback, ...]:
        return self.declared if name == "orders.create" else ()


def ctx_with(
    tools: ScopedToolGateway,
    node: str,
    facts: Mapping[str, Fact] = IDS,
    graph: CompiledGraph = GRAPH,
) -> WalkerNodeContext:
    def scope(_: VisitScope) -> ScopedToolGateway:
        return tools

    return context(graph, node, ctx=facts, services=replace(SERVICES, tool_scope=scope))


FETCH = GRAPH.node("fetch").spec
ACT = GRAPH.node("order").spec


async def test_fetch_saves_every_call_with_its_tool_call_id() -> None:
    tools = FakeTools(
        reads={
            "items.get": success("items.get", {"price": Decimal("2.50")}),
            "items.extra": success("items.extra", {"colour": "red"}),
        }
    )
    result = await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch"))
    assert isinstance(result, Follow)
    assert result.label == "next"
    item = result.writes["ctx.item"]
    assert item is not None
    assert item.value == {"price": Decimal("2.50")}
    assert item.provenance.tool_call_id == CALL_ID
    assert result.output == {"item": {"price": Decimal("2.50")}, "extra": {"colour": "red"}}


async def test_fetch_leaves_unknown_inputs_out_and_passes_the_deadline() -> None:
    tools = FakeTools(
        reads={
            "items.get": success("items.get", {}),
            "items.extra": success("items.extra", {}),
        }
    )
    await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch"))
    requests = {name: (request, deadline) for name, request, deadline in tools.calls}
    assert requests["items.get"] == ({"item_id": "i-1"}, NOW + timedelta(seconds=3))


async def test_failed_optional_call_clears_its_slot_and_continues() -> None:
    tools = FakeTools(
        reads={
            "items.get": success("items.get", {"price": Decimal("1")}),
            "items.extra": failure("items.extra", ToolErrorCategory.TRANSIENT),
        }
    )
    facts = {**IDS, "extra": fact({"colour": "old"})}
    result = await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch", facts))
    assert isinstance(result, Follow)
    assert result.label == "next"
    assert result.writes["ctx.extra"] is None


async def test_business_failure_takes_its_declared_edge() -> None:
    """`business_error.<reason>` when declared, else `error`."""
    tools = FakeTools(
        reads={
            "items.get": failure("items.get", ToolErrorCategory.NOT_FOUND, "NOT_FOUND"),
            "items.extra": success("items.extra", {"colour": "red"}),
        }
    )
    result = await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch"))
    assert isinstance(result, Follow)
    assert result.label == "business_error.NOT_FOUND"
    assert result.writes["ctx.item"] is None
    assert result.writes["ctx.extra"] is not None


async def test_undeclared_business_reason_and_faults_take_error() -> None:
    for failed in (
        failure("items.get", ToolErrorCategory.BUSINESS_REJECTION, "DATA_UNAVAILABLE"),
        failure("items.get", ToolErrorCategory.TRANSIENT),
    ):
        tools = FakeTools(reads={"items.get": failed, "items.extra": success("items.extra", {})})
        result = await FetchExecutor().execute(FETCH, ctx_with(tools, "fetch"))
        assert isinstance(result, Follow)
        assert result.label == "error"
        assert result.audit == {"failed": {"item": failed.category.value}}


async def test_fetch_without_a_gateway_fails_the_traversal() -> None:
    result = await FetchExecutor().execute(FETCH, context(GRAPH, "fetch", ctx=IDS))
    assert isinstance(result, Fail)


async def test_act_confirmed_saves_the_result_and_registers_the_correlation() -> None:
    tools = FakeTools(
        write=ActOutcome(status=ActStatus.CONFIRMED, tool_call_id=WRITE_ID, data={"ref": "R-9"})
    )
    result = await ActExecutor().execute(ACT, ctx_with(tools, "order"))
    assert isinstance(result, Follow)
    assert result.label == "confirmed"
    order = result.writes["ctx.order"]
    assert order is not None
    assert order.value == {"ref": "R-9"}
    assert order.provenance.tool_call_id == WRITE_ID
    assert tools.acts == [
        (
            "orders.create",
            {"item_id": "i-1", "quantity": 2},
            "order:i-1",
            NOW + timedelta(seconds=5),
        )
    ]
    assert tools.correlations == [("provider", "R-9")]
    assert result.audit["correlation"] == "registered"


async def test_act_failed_and_unknown_follow_their_edges_without_writes() -> None:
    for status, label in ((ActStatus.FAILED, "failed"), (ActStatus.UNKNOWN, "unknown")):
        tools = FakeTools(write=ActOutcome(status=status, tool_call_id=WRITE_ID))
        result = await ActExecutor().execute(ACT, ctx_with(tools, "order"))
        assert isinstance(result, Follow)
        assert result.label == label
        assert result.writes == {}
        assert tools.correlations == []


async def test_act_with_an_unknown_key_never_writes() -> None:
    """No derived key, no write."""
    tools = FakeTools()
    result = await ActExecutor().execute(ACT, ctx_with(tools, "order", facts={}))
    assert isinstance(result, Follow)
    assert result.label == "failed"
    assert tools.acts == []


async def test_act_with_an_unknown_key_clears_a_previous_reply() -> None:
    tools = FakeTools()
    act = ACT.model_copy(update={"save_reply_message_as": "ctx.reply"})
    result = await ActExecutor().execute(
        act, ctx_with(tools, "order", facts={"reply": fact("Previous reply")})
    )
    assert isinstance(result, Follow)
    assert result.label == "failed"
    assert result.writes == {"ctx.reply": None}
    assert tools.acts == []


async def test_act_correlation_with_unknown_key_is_skipped() -> None:
    tools = FakeTools(write=ActOutcome(status=ActStatus.CONFIRMED, tool_call_id=WRITE_ID, data={}))
    result = await ActExecutor().execute(ACT, ctx_with(tools, "order"))
    assert isinstance(result, Follow)
    assert result.label == "confirmed"
    assert tools.correlations == []
    assert result.audit["correlation"] == "key UNKNOWN: not registered"


# --- derived status-update wiring ---------------------------------------------------

DERIVED = compile_graph(
    ROOT_HEADER
    + """
context:
  id:     {type: string, source: CUSTOMER}
  order:  {type: map, source: ENTERPRISE}
entry: order
nodes:
  order:
    type: ACT
    tool: orders.create
    input: {item_id: ctx.id, quantity: 1}
    idempotency_key: "'order:' + ctx.id"
    save_as: ctx.order
    edges: {confirmed: done, failed: done, unknown: done}
  done: {type: COMPLETE, outcome: DONE}
"""
)
UPDATES = (Callback(source="provider", reference="receipt.ref"),)


def confirmed(data: Value) -> ActOutcome:
    return ActOutcome(status=ActStatus.CONFIRMED, tool_call_id=WRITE_ID, data=data)


async def test_act_without_correlate_registers_the_declared_callbacks() -> None:
    tools = FakeTools(write=confirmed({"receipt": {"ref": "R-1"}}), declared=UPDATES)
    node = DERIVED.node("order").spec
    result = await ActExecutor().execute(node, ctx_with(tools, "order", graph=DERIVED))
    assert isinstance(result, Follow)
    assert result.label == "confirmed"
    assert tools.correlations == [("provider", "R-1")]
    assert result.audit["correlation"] == "registered"
    assert result.audit["correlation_source"] == "provider"
    assert result.audit["correlation_key"] == "R-1"
    assert result.audit["correlation_derived"] is True


async def test_act_registers_every_declared_callback() -> None:
    both = (*UPDATES, Callback(source="mirror", reference="id"))
    tools = FakeTools(write=confirmed({"receipt": {"ref": "R-1"}, "id": 42}), declared=both)
    node = DERIVED.node("order").spec
    result = await ActExecutor().execute(node, ctx_with(tools, "order", graph=DERIVED))
    assert isinstance(result, Follow)
    assert tools.correlations == [("provider", "R-1"), ("mirror", "42")]
    assert isinstance(result.audit["correlations"], list)


async def test_explicit_correlate_wins_over_the_declaration() -> None:
    tools = FakeTools(write=confirmed({"ref": "R-9", "receipt": {"ref": "X"}}), declared=UPDATES)
    result = await ActExecutor().execute(ACT, ctx_with(tools, "order"))
    assert isinstance(result, Follow)
    assert tools.correlations == [("provider", "R-9")]
    assert "correlation_derived" not in result.audit


async def test_a_declared_reference_missing_from_the_result_registers_nothing() -> None:
    tools = FakeTools(write=confirmed({"receipt": {}}), declared=UPDATES)
    node = DERIVED.node("order").spec
    result = await ActExecutor().execute(node, ctx_with(tools, "order", graph=DERIVED))
    assert isinstance(result, Follow)
    assert result.label == "confirmed"
    assert tools.correlations == []
    assert result.audit["correlation"] == "key UNKNOWN: not registered"


async def test_a_tool_without_callbacks_registers_nothing() -> None:
    tools = FakeTools(write=confirmed({"ref": "R-1"}))
    node = DERIVED.node("order").spec
    result = await ActExecutor().execute(node, ctx_with(tools, "order", graph=DERIVED))
    assert isinstance(result, Follow)
    assert tools.correlations == []
    assert "correlation" not in result.audit


async def test_no_registration_unless_the_write_is_confirmed() -> None:
    for status in (ActStatus.FAILED, ActStatus.UNKNOWN):
        tools = FakeTools(write=ActOutcome(status=status, tool_call_id=WRITE_ID), declared=UPDATES)
        node = DERIVED.node("order").spec
        await ActExecutor().execute(node, ctx_with(tools, "order", graph=DERIVED))
        assert tools.correlations == []


# --- through the real gateway: expression values → request model types -----------------------


class Size(StrEnum):
    SMALL = "SMALL"
    LARGE = "LARGE"


class RangeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    from_date: date
    to_date: date
    amount: Decimal
    size: Size | None = None


class TypedToy(Connector):
    package: ClassVar[str] = "acme"

    def __init__(self) -> None:
        self.requests: list[RangeRequest] = []

    @operation("usage.range", op_class=OpClass.READ, request=RangeRequest, response=None)
    async def usage_range(
        self, request: RangeRequest, context: OperationContext
    ) -> OperationOutcome:
        self.requests.append(request)
        return RawResponse(data=None)


TYPED = compile_graph(
    ROOT_HEADER
    + """
context:
  day: {type: datetime, source: ENTERPRISE}
  due: {type: decimal, source: ENTERPRISE}
entry: usage
nodes:
  usage:
    type: FETCH
    calls:
      a: {tool: usage.range, input: {from_date: ctx.day, to_date: "'2026-09-05'", amount: 12, size: "'LARGE'"}}
      b: {tool: usage.range, input: {from_date: ctx.day, to_date: ctx.day, amount: ctx.due}}
    edges: {next: usage, error: usage}
"""
)


async def test_expression_values_are_coerced_to_the_request_model(
    frozen_clock: FrozenClock,
) -> None:
    """Coordinator (GHB): midnight timestamps → dates, ISO strings → dates, ints/decimals →
    `Decimal`, strings → enum members; nothing is sent as a guess."""
    toy = TypedToy()
    gateway = ToolGateway([toy], clock=frozen_clock, target=TargetEnvironment.LOCAL)
    tools = ScopedTools(gateway, tools=frozenset({"usage.range"}), scope=CallScope())
    midnight = fact(datetime(2026, 9, 1, tzinfo=UTC))
    result = await FetchExecutor().execute(
        TYPED.node("usage").spec,
        ctx_with(tools, "usage", {"day": midnight, "due": fact(Decimal("3.50"))}, TYPED),
    )
    assert isinstance(result, Follow)
    assert result.label == "next"
    by_amount = {request.amount: request for request in toy.requests}
    assert by_amount[Decimal("12")] == RangeRequest(
        from_date=date(2026, 9, 1), to_date=date(2026, 9, 5), amount=Decimal(12), size=Size.LARGE
    )
    assert by_amount[Decimal("3.50")].to_date == date(2026, 9, 1)
