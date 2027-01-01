"""The channel session of the turn reaches every operation's `OperationContext`."""

from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from pydantic import BaseModel
from structlog.testing import capture_logs

from engine.bootstrap import ToolBundle, build_container, build_tools
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.graph.tools import OpClass
from engine.nodes.ports import ScopedToolGateway
from engine.runtime.services import VisitScope
from engine.tools.results import ActStatus, CallScope, Success
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import Connector, OperationContext, RawResponse, operation
from tests.conftest import make_settings
from tests.nodes.support import ROOT_HEADER, SERVICES, TRAVERSAL, compile_graph, context
from tests.tools.toy import item
from tests.tools.writes import build_writes

SESSION = "019ad2c4-0000-7000-8000-0000008f3a1c"
GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  item: {type: map, source: ENTERPRISE}
entry: fetch
nodes:
  fetch:
    type: FETCH
    calls:
      item: {tool: items.get, input: {item_id: "'1'"}, save_as: ctx.item}
    edges: {next: fetch, error: fetch}
"""
)


class ItemRequest(BaseModel):
    item_id: str


class Item(BaseModel):
    name: str


class Items(Connector):
    package = "items"

    def __init__(self) -> None:
        self.contexts: list[OperationContext] = []

    @operation("items.get", op_class=OpClass.READ, request=ItemRequest, response=Item)
    async def get(self, request: ItemRequest, context: OperationContext) -> RawResponse:
        self.contexts.append(context)
        return RawResponse(Item(name="lamp"))


@pytest.fixture
async def tools(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[tuple[ToolBundle, Items]]:
    container = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    items = Items()
    bundle = build_tools(container, connectors=[items])
    yield bundle, items
    await bundle.aclose()
    await container.aclose()


def visit(turn_session_id: str | None) -> VisitScope:
    return VisitScope(
        traversal_id=TRAVERSAL,
        visit_seq=1,
        graph=GRAPH,
        node=GRAPH.node("fetch"),
        turn_session_id=turn_session_id,
    )


@pytest.mark.parametrize("session", [SESSION, None])
async def test_a_visit_hands_its_channel_session_to_the_operation(
    tools: tuple[ToolBundle, Items], session: str | None
) -> None:
    bundle, items = tools

    with capture_logs() as logs:
        result = await bundle.scope(visit(session)).call("items.get", {"item_id": "1"})

    assert isinstance(result, Success)
    assert [context.turn_session_id for context in items.contexts] == [session]
    logged = [log["turn_session_id"] for log in logs if log["event"] == "tool.turn_session"]
    assert logged == ([session] if session else [])


def test_the_visit_takes_the_wake_s_channel_session(tools: tuple[ToolBundle, Items]) -> None:
    bundle, _ = tools
    seen: list[VisitScope] = []

    def scope(visit: VisitScope) -> ScopedToolGateway:
        seen.append(visit)
        return bundle.scope(visit)

    services = replace(SERVICES, tool_scope=scope)
    assert context(GRAPH, "fetch", services=services, turn_session_id=SESSION).tools is not None
    assert context(GRAPH, "fetch", services=services).tools is not None

    assert [visit.turn_session_id for visit in seen] == [SESSION, None]


async def test_a_write_through_the_act_protocol_hands_on_the_channel_session(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    w = await build_writes(frozen_clock, seeded_ids)
    w.toy.will("items.create", item())
    tools = ScopedTools(
        w.gateway,
        tools=frozenset({"items.create"}),
        scope=CallScope(traversal_id=w.traversal_id, node_id="order", turn_session_id=SESSION),
        ids=seeded_ids,
        act=w.act,
    )

    outcome = await tools.act("items.create", {"item_id": "i", "quantity": 1}, idempotency_key="k")

    assert outcome.status is ActStatus.CONFIRMED
    assert [context.turn_session_id for _, _, context in w.toy.calls] == [SESSION]
