"""Keyed waits end to end, on memory and on Postgres: a `WAIT_EVENT` takes only the event, or hint,
for its own key. The graph opens a ticket, times out, and opens a second one, so two references
of one source are live in the traversal; a late callback for the first must not end the second
wait (W1/W2), an early callback for the second must still be taken, and the
signal poll does not wake the traversal for signals its wait cannot take (analysis #8)."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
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
from engine.domain.signal import Signal, SignalKind
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.events.intake import EventAccepted, EventIntake
from engine.graph.extensions import GraphExtensions
from engine.graph.tools import Callback, OpClass
from engine.persistence.memory.store import MemoryStore
from engine.tools.catalog import register_connector
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, RawResponse, operation
from tests.events.support import (
    AUTHORITATIVE,
    HINT,
    callback_body,
    hint_body,
    order_sources,
    signed,
)
from tests.graph_fixtures import load_registry
from tests.persistence.contracts.conftest import _truncate_engine_tables
from tests.runtime.harness import Harness, RecordingListener, runtime_settings

GRAPHS = Path(__file__).parent / "fixtures" / "keyed"
GRAPH = "ticket_retry@1"
HINT_SECRET_HEADERS = "hint-secret"


class OpenRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str


class Opened(BaseModel):
    reference_id: str


class Tickets(Connector):
    """A write whose provider sends updates for each reference it hands out (ref-1, ref-2)."""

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
        return RawResponse(data={"reference_id": f"ref-{self.opened}"})


def install(extensions: GraphExtensions) -> None:
    register_connector(extensions, Tickets)


@dataclass
class World:
    harness: Harness
    intake: EventIntake

    async def callback(self, ref: str) -> EventAccepted:
        body = callback_body(event_id=f"{ref}-PAID", ref=ref)
        accepted = await self.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(accepted, EventAccepted)
        return accepted

    async def hint(self, ref: str) -> EventAccepted:
        from pydantic import SecretStr

        body = hint_body(event_id=f"hint-{ref}", ref=ref)
        accepted = await self.intake.receive(HINT, body, signed(body, SecretStr("hint-secret")))
        assert isinstance(accepted, EventAccepted)
        return accepted

    async def in_second_wait(self) -> TraversalId:
        """Start, let the first wait time out, and stop at the second wait (key ref-2)."""
        started = await self.harness.start(GRAPH)
        await self.harness.advance(timedelta(hours=1, seconds=1))
        wait = await self.harness.open_wait(started.traversal_id)
        assert wait is not None
        assert (wait.node_id, wait.event_key) == ("await_second", "ref-2")
        return started.traversal_id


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
        tools = build_tools(
            container,
            connectors=[Tickets()],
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


async def test_a_late_callback_for_an_earlier_reference_does_not_end_the_next_wait(
    make_world: WorldFactory,
) -> None:
    async with make_world() as world:
        harness = world.harness
        traversal_id = await world.in_second_wait()
        visits = len(await harness.visits(traversal_id))

        late = await world.callback("ref-1")
        assert late.traversal_id == traversal_id
        await harness.tick()

        traversal = await harness.traversal(traversal_id)
        assert traversal.status is TraversalStatus.WAITING_EVENT
        assert traversal.wait is not None
        assert traversal.wait.event_key == "ref-2"
        assert len(await harness.visits(traversal_id)) == visits

        await world.callback("ref-2")
        await harness.tick()

        done = await harness.traversal(traversal_id)
        assert done.status is TraversalStatus.COMPLETED
        assert done.outcome == "RECEIVED"
        callback = done.frames[0].ctx["callback"].value
        assert isinstance(callback, dict)
        assert callback["reference_id"] == "ref-2"
        last = (await harness.visits(traversal_id))[-2]
        assert (last.node_id, last.edge_label) == ("await_second", "next")


async def test_hint_for_an_earlier_reference_is_ignored(make_world: WorldFactory) -> None:
    async with make_world() as world:
        harness = world.harness
        traversal_id = await world.in_second_wait()
        visits = len(await harness.visits(traversal_id))

        stale = await world.hint("ref-1")
        assert stale.traversal_id == traversal_id
        await harness.tick()

        traversal = await harness.traversal(traversal_id)
        assert traversal.status is TraversalStatus.WAITING_EVENT
        assert len(await harness.visits(traversal_id)) == visits

        await world.hint("ref-2")
        await harness.tick()

        hinted = (await harness.visits(traversal_id))[-2]
        assert (hinted.node_id, hinted.edge_label) == ("await_second", "hint.order_hint")


async def test_an_early_event_for_the_coming_key_is_still_buffered(
    make_world: WorldFactory,
) -> None:
    """Ref-2's callback beats the second action, which then registers it."""
    async with make_world() as world:
        harness = world.harness
        started = await harness.start(GRAPH)
        early = await world.callback("ref-2")
        assert early.traversal_id is None  # nothing registered ref-2 yet

        await harness.advance(timedelta(hours=1, seconds=1))
        await harness.tick()

        done = await harness.traversal(started.traversal_id)
        assert done.status is TraversalStatus.COMPLETED
        assert done.outcome == "RECEIVED"


async def test_an_unconsumable_signal_is_not_woken_every_tick(make_world: WorldFactory) -> None:
    async with make_world() as world:
        harness = world.harness
        traversal_id = await world.in_second_wait()
        await world.callback("ref-1")

        reports = [await harness.tick() for _ in range(3)]

        assert [r.signal_wakes for r in reports] == [0, 0, 0]
        assert len(await harness.pending_signals(traversal_id)) == 1


async def test_an_early_signal_is_still_taken_when_its_wait_opens(
    make_world: WorldFactory,
) -> None:
    """A signal for the coming key sits in the mailbox while the first wait is open; the poll
    leaves it alone, and the wait that opens for that key takes it."""
    async with make_world() as world:
        harness = world.harness
        started = await harness.start(GRAPH)
        await harness.runtime.signal(
            started.traversal_id,
            Signal(
                kind=SignalKind.EVENT,
                dedupe_key="order_callback:ref-2-PAID",
                source=AUTHORITATIVE,
                payload={"reference_id": "ref-2", "status": "PAID"},
                correlation_key="ref-2",
            ),
        )

        assert [(await harness.tick()).signal_wakes for _ in range(2)] == [0, 0]
        assert len(await harness.pending_signals(started.traversal_id)) == 1

        await harness.advance(timedelta(hours=1, seconds=1))

        done = await harness.traversal(started.traversal_id)
        assert done.status is TraversalStatus.COMPLETED
        assert done.outcome == "RECEIVED"
        assert await harness.pending_signals(started.traversal_id) == []
