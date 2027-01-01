"""`GpuCloudMockWorld` against the real mock app over ASGI: fixtures, event entries as signed
callbacks the mock sends itself, faults, and created-record counts."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx
import pytest

from engine.application.builder.ports import InlineFixture
from engine.domain.clock import FrozenClock
from engine.tools.sdk import OperationContext
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.provider import MockBackend, MockWorld
from simulator.spec import FaultSpec
from simulator.spec.script import EventMode
from simulator.tenants.gpucloud import provider

ENGINE_URL = "http://engine.test"
RESTART = {"account_id": "AK-1001", "reason": "test"}


@dataclass
class Engine:
    """Records the callbacks the mock posts."""

    status: int = 200
    received: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.received.append(request)
        return httpx.Response(self.status, json={})


@pytest.fixture
def engine() -> Engine:
    return Engine()


@pytest.fixture
async def backend(frozen_clock: FrozenClock, engine: Engine) -> AsyncIterator[MockBackend]:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(engine.handle), base_url=ENGINE_URL
    ) as engine_http:
        opened = provider.open_mock(
            clock=frozen_clock, engine_url=ENGINE_URL, engine_http=engine_http
        )
        yield opened
        await opened.aclose()


@pytest.fixture
def world(backend: MockBackend) -> MockWorld:
    return backend.world


def _event(key: str, status: str = "SUCCEEDED", mode: EventMode = "deliver") -> ResolvedEvent:
    return ResolvedEvent(source="instance_operation", key=key, status=status, payload={}, mode=mode)


async def _restart(backend: MockBackend) -> str:
    """Start a restart through the connector; the operation id the mock gave it."""
    bound = next(op for op in backend.connector.operations() if op.spec.name == "instances.restart")
    request = bound.spec.request.model_validate({**RESTART, "instance_id": "gpu-nil-01"})
    await bound.handler(
        request, OperationContext(idempotency_key="k-1", caller_address="5550100001")
    )
    key = await backend.world.latest_key("instance_operation")
    assert key is not None
    return key


async def test_a_fixture_loads_its_customer_and_its_sentence(world: MockWorld) -> None:
    assert await world.load_fixture("healthy") is None

    assert [c.user_key for c in await world.customers()] == ["5550100001"]
    assert world.fixture_label


async def test_an_unknown_fixture_is_refused(world: MockWorld) -> None:
    refused = await world.load_fixture("no_such")

    assert isinstance(refused, ActionFailed)
    assert "no_such" in refused.reason


async def test_inline_data_changes_a_bundled_fixture(world: MockWorld) -> None:
    customer = InlineFixture(base="healthy", data={"summary": "Changed for this test"})

    assert await world.load_fixture(customer) is None
    assert len(await world.customers()) == 1
    assert world.fixture_label is None


async def test_a_delivered_event_sends_one_signed_callback(
    backend: MockBackend, engine: Engine
) -> None:
    await backend.world.load_fixture("healthy")
    key = await _restart(backend)

    assert await backend.world.post_event(_event(key)) is None

    [callback] = engine.received
    body = json.loads(callback.content)
    assert (body["operation_id"], body["status"]) == (key, "SUCCEEDED")
    assert any("signature" in name.lower() for name in callback.headers)


async def test_a_settled_operation_sends_nothing(backend: MockBackend, engine: Engine) -> None:
    await backend.world.load_fixture("healthy")
    key = await _restart(backend)

    assert await backend.world.post_event(_event(key, "FAILED", "settle")) is None
    assert engine.received == []


async def test_a_callback_the_engine_refuses_is_reported(
    backend: MockBackend, engine: Engine
) -> None:
    await backend.world.load_fixture("healthy")
    key = await _restart(backend)
    engine.status = 401

    refused = await backend.world.post_event(_event(key))

    assert isinstance(refused, ActionFailed)
    assert "401" in refused.reason


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (ResolvedEvent(source="nope", key="x", status="SUCCEEDED"), "unknown event source"),
        (_event("op-000001", "HALF_DONE"), "status must be one of"),
        (_event("op-000001", mode="settled_hint"), "no hint events"),
        (_event("op-999999"), "op-999999"),
        (
            ResolvedEvent(
                source="instance_operation", key="x", status="SUCCEEDED", payload={"a": 1}
            ),
            "payload keys",
        ),
    ],
)
async def test_events_the_mock_cannot_send_are_refused(
    world: MockWorld, event: ResolvedEvent, reason: str
) -> None:
    await world.load_fixture("healthy")

    refused = await world.post_event(event)

    assert isinstance(refused, ActionFailed)
    assert reason in refused.reason


async def test_created_records_are_counted_from_the_loaded_fixture(backend: MockBackend) -> None:
    await backend.world.load_fixture("multi_instance")
    assert await backend.world.created_count("tickets") == 0  # one came with the fixture

    await backend.world.load_fixture("healthy")
    await _restart(backend)

    assert await backend.world.created_count("operations") == 1
    assert await backend.world.created_count("unheard_of") == 0


async def test_only_the_mocks_fault_kinds_are_taken(world: MockWorld) -> None:
    assert await world.inject_fault(FaultSpec(tool="accounts.find", kind="error")) is None

    refused = await world.inject_fault(FaultSpec(tool="accounts.find", kind="earthquake"))

    assert isinstance(refused, ActionFailed)
    assert "lost_reply" in refused.reason
