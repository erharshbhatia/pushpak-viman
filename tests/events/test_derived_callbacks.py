"""Derived callbacks end to end, on memory and on Postgres: an `ACT` with no `correlate` registers the
status updates its tool declares, and a `WAIT_EVENT` with no `key` is answered by them,
through signed webhook intake. Covers the durable round trip and an update that arrives before
the action (held unmatched, delivered when the correlation is registered)."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import create_async_engine

from engine.bootstrap import (
    build_container,
    build_event_intake,
    build_runtime,
    build_tools,
    build_unmatched_delivery,
)
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.inbox import InboxStatus
from engine.domain.outcome import Waiting
from engine.domain.traversal import TraversalStatus
from engine.events.intake import EventAccepted, EventIntake
from engine.graph.extensions import GraphExtensions
from engine.graph.tools import Callback, OpClass
from engine.persistence.memory.store import MemoryStore
from engine.tools.catalog import register_connector
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, RawResponse, operation
from tests.events.support import AUTHORITATIVE, callback_body, order_sources, signed
from tests.graph_fixtures import load_registry
from tests.persistence.contracts.conftest import _truncate_engine_tables
from tests.runtime.harness import Harness, RecordingListener, runtime_settings

GRAPHS = Path(__file__).parent / "fixtures" / "derived"
GRAPH = "ticket_wait@1"


class OpenRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str


class Opened(BaseModel):
    reference_id: str


class Tickets(Connector):
    """A generic write whose provider later sends updates on the test's authoritative source."""

    package = "acme"

    def __init__(self) -> None:
        self.opened = 0

    @operation(
        "tickets.open",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=OpenRequest,
        response=Opened,
        callbacks=[Callback(source=AUTHORITATIVE, reference="reference_id")],
    )
    async def open(self, request: OpenRequest, context: OperationContext) -> OperationOutcome:
        self.opened += 1
        return RawResponse(data={"reference_id": "ref-1"})


def install(extensions: GraphExtensions) -> None:
    register_connector(extensions, Tickets)


@dataclass
class World:
    harness: Harness
    intake: EventIntake
    tickets: Tickets


type WorldFactory = Callable[[], AbstractAsyncContextManager[World]]


@pytest.fixture(params=["memory", "postgres"])
async def make_world(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[WorldFactory]:
    kind: Literal["memory", "postgres"] = request.param
    url: str | None = request.getfixturevalue("postgres_url") if kind == "postgres" else None
    store = MemoryStore() if kind == "memory" else None

    @asynccontextmanager
    async def world() -> AsyncIterator[World]:
        container = build_container(
            runtime_settings(database_url=url),
            clock=frozen_clock,
            ids=seeded_ids,
            persistence=kind,
            configure_logs=False,
            memory_store=store,
        )
        sources = order_sources()
        tickets = Tickets()
        tools = build_tools(
            container,
            connectors=[tickets],
            correlation_listener=build_unmatched_delivery(container, sources),
        )
        listener = RecordingListener()
        bundle = build_runtime(
            container,
            load_registry(GRAPHS, extension_hooks=[install]),
            listener=listener,
            tool_scope=tools.scope,
            extension_hooks=[install],
        )
        try:
            yield World(
                harness=Harness(
                    container=container, bundle=bundle, clock=frozen_clock, listener=listener
                ),
                intake=build_event_intake(container, sources),
                tickets=tickets,
            )
        finally:
            await container.aclose()

    try:
        yield world
    finally:
        if url is not None:
            engine = create_async_engine(url)
            try:
                await _truncate_engine_tables(engine)
            finally:
                await engine.dispose()


async def test_the_action_links_its_declared_updates_and_the_wait_receives_them(
    make_world: WorldFactory,
) -> None:
    async with make_world() as world:
        harness = world.harness
        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Waiting)
        async with harness.container.uow_factory() as uow:
            correlation = await uow.correlations.lookup(
                "default", AUTHORITATIVE, "ref-1", now=harness.clock.now()
            )
        assert correlation is not None
        assert (correlation.traversal_id, correlation.node_id) == (
            started.traversal_id,
            "open_ticket",
        )

        body = callback_body()
        accepted = await world.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(accepted, EventAccepted)
        assert (accepted.status, accepted.traversal_id) == (
            InboxStatus.MATCHED,
            started.traversal_id,
        )
        await harness.tick()

        traversal = await harness.traversal(started.traversal_id)
        assert traversal.status is TraversalStatus.COMPLETED
        assert traversal.outcome == "RECEIVED"
        callback = traversal.frames[0].ctx["callback"].value
        assert isinstance(callback, dict)
        assert callback["status"] == "PAID"
        visits = {v.node_id: v for v in await harness.visits(started.traversal_id)}
        act = visits["open_ticket"].result["audit"]
        assert isinstance(act, dict)
        assert act["correlation"] == "registered"
        assert act["correlation_derived"] is True
        assert act["correlation_key"] == "ref-1"
        assert world.tickets.opened == 1


async def test_an_update_that_arrives_before_the_action_is_delivered_to_the_wait(
    make_world: WorldFactory,
) -> None:
    """The provider's update beats the derived registration."""
    async with make_world() as world:
        harness = world.harness
        body = callback_body()
        early = await world.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(early, EventAccepted)
        assert (early.status, early.traversal_id) == (InboxStatus.UNMATCHED, None)

        started = await harness.start(GRAPH)
        await harness.tick()

        traversal = await harness.traversal(started.traversal_id)
        assert traversal.status is TraversalStatus.COMPLETED
        assert traversal.outcome == "RECEIVED"
        async with harness.container.uow_factory() as uow:
            inbox = await uow.event_inbox.get(early.inbox_id)
        assert inbox is not None
        assert (inbox.status, inbox.traversal_id) == (InboxStatus.MATCHED, started.traversal_id)
