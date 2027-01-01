"""A toy graph that reads and writes through the gateway against the
in-process mock API survives a crash between the write and its record, and timeouts.
Runs the durable runtime on memory storage."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

import httpx
import pytest
from pydantic import AnyHttpUrl

from connectors_gpucloud.connector import GpuCloudConnector, build_connector
from connectors_gpucloud.extension import install as install_gpucloud
from connectors_gpucloud.models import RestartInstanceRequest
from connectors_gpucloud.settings import GpuCloudSettings
from engine.bootstrap import Container, build_container, build_runtime, build_tools
from engine.conversation.wake_context import ConversationValues
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn
from engine.expr.unknown import UNKNOWN
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import NodeResult
from engine.persistence.memory.store import MemoryStore
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.durable.runtime import DurableGraphRuntime
from engine.runtime.durable.sweepers import Sweepers
from engine.runtime.port import ConversationView, Started, StartRequest
from engine.tools.sdk import OperationContext, OperationOutcome
from mock_gpucloud.app import create_app
from mock_gpucloud.config import MockSettings
from mock_gpucloud.deps import MockServices
from mock_gpucloud.faults import FaultKind, FaultRule
from tests.conftest import make_settings
from tests.graph_fixtures import load_registry
from tests.tools.toy import SimulatedCrash

GRAPHS = Path(__file__).parent / "fixtures"


@dataclass
class Provider:
    connector: GpuCloudConnector
    mock: MockServices
    restarts: list[str]


@pytest.fixture
async def provider(frozen_clock: FrozenClock) -> AsyncIterator[Provider]:
    app = create_app(
        MockSettings(
            _env_file=None,
            engine_url="http://engine.test",
            public_url="http://mock.test",
            allowed_hosts=["mock.test"],
            timeout_hang_s=1.0,
            restart_finishes_after_s=None,
            scenarios=["healthy"],
        ),
        clock=frozen_clock,
    )
    services = app.state.services
    assert isinstance(services, MockServices)
    connector = build_connector(
        GpuCloudSettings(_env_file=None, base_url=AnyHttpUrl("http://mock.test")),
        transport=httpx.ASGITransport(app=app),
    )
    restarts: list[str] = []
    original = connector.restart_instance

    async def counted(
        request: RestartInstanceRequest, context: OperationContext
    ) -> OperationOutcome:
        restarts.append(context.idempotency_key or "")
        return await original(request, context)

    replace_handler(connector, counted)
    yield Provider(connector=connector, mock=services, restarts=restarts)
    await connector.aclose()
    await services.sender.aclose()


type RestartHandler = Callable[
    [RestartInstanceRequest, OperationContext], Awaitable[OperationOutcome]
]


def replace_handler(connector: GpuCloudConnector, handler: RestartHandler) -> None:
    """Swap the instance's `instances.restart` handler (the gateway binds handlers by
    attribute, so the operation spec on the class still applies)."""
    object.__setattr__(connector, "restart_instance", handler)


@dataclass
class Engine:
    container: Container
    runtime: DurableGraphRuntime
    sweepers: Sweepers

    async def rows(self, traversal_id: TraversalId) -> list[ToolCallRecord]:
        async with self.container.uow_factory() as uow:
            page = await uow.tool_calls.list_for_traversal(traversal_id, limit=50)
        return list(page.items)

    async def open_case(self) -> CaseId:
        case_id = CaseId(self.container.ids.new())
        async with self.container.uow_factory() as uow:
            await uow.cases.open(
                Case(
                    case_id=case_id,
                    tenant_id=self.container.settings.runtime.tenant_id,
                    status=CaseStatus.OPEN,
                    owner=CaseOwner.AUTOMATION,
                    priority=3,
                    version=1,
                    opened_at=self.container.clock.now(),
                )
            )
            await uow.commit()
        return case_id

    async def start(self, case: CaseId) -> Started:
        started = await self.runtime.start_traversal(
            StartRequest(graph="toy_restart@1", case_id=case)
        )
        assert isinstance(started, Started)
        return started


class CustomerWrites(ConversationValues):
    """Every wake serves the owner of the fixture's account; no chat is stored."""

    async def load(
        self, uow: UnitOfWork, traversal: Traversal, turn: Turn | None
    ) -> ConversationView:
        return ConversationView(UNKNOWN, caller_address="5550100001")


@asynccontextmanager
async def engine(
    provider: Provider,
    clock: FrozenClock,
    ids: UuidV7Generator,
    store: MemoryStore,
    owner: str,
    executors: ExecutorRegistry | None = None,
) -> AsyncIterator[Engine]:
    container = build_container(
        make_settings(),
        clock=clock,
        ids=ids,
        persistence="memory",
        configure_logs=False,
        memory_store=store,
    )
    tools = build_tools(container, connectors=[provider.connector])
    bundle = build_runtime(
        container,
        load_registry(GRAPHS, extension_hooks=[install_gpucloud]),
        tool_scope=tools.scope,
        extension_hooks=[install_gpucloud],
        owner=owner,
        executors=executors,
        conversation_context=CustomerWrites(),
    )
    try:
        yield Engine(container=container, runtime=bundle.runtime, sweepers=bundle.sweepers)
    finally:
        await container.aclose()  # the connector outlives both workers (the fixture closes it)


def operations_under(provider: Provider, key: str) -> list[str]:
    """What the provider created: one restart, and under this idempotency key."""
    created = list(provider.mock.state.records.operations)
    assert [provider.mock.state.records.created_under("operation", key)] == created
    return created


def crash_after_write(provider: Provider) -> Callable[[], None]:
    """Make the next restart take effect at the provider and then kill the process."""
    inner = provider.connector.restart_instance

    async def crashing(
        request: RestartInstanceRequest, context: OperationContext
    ) -> OperationOutcome:
        replace_handler(provider.connector, inner)
        await inner(request, context)
        raise SimulatedCrash("process died after the provider accepted the restart")

    def arm() -> None:
        replace_handler(provider.connector, crashing)

    return arm


async def test_happy_path_reads_in_parallel_and_writes_once(
    provider: Provider, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    store = MemoryStore()
    async with engine(provider, frozen_clock, seeded_ids, store, "worker-a") as e:
        started = await e.start(await e.open_case())
        view = await e.runtime.get(started.traversal_id)
        rows = await e.rows(started.traversal_id)
    assert view is not None
    assert view.outcome == "REQUESTED"
    operations = sorted(row.operation for row in rows)
    assert operations == [
        "accounts.find",
        "instances.get_health",
        "instances.restart",
    ]
    assert all(row.status is ToolCallStatus.CONFIRMED for row in rows)
    assert len(provider.restarts) == 1


async def test_crash_between_write_and_record_recovers_without_a_second_write(
    provider: Provider, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    store = MemoryStore()
    crash_after_write(provider)()
    async with engine(provider, frozen_clock, seeded_ids, store, "worker-a") as a:
        case = await a.open_case()
        with pytest.raises(SimulatedCrash):
            await a.start(case)
        async with a.container.uow_factory() as uow:
            crashed = await uow.traversals.find_open(case, "toy_restart")
        assert crashed is not None
        (pending,) = [r for r in await a.rows(crashed.id) if r.operation == "instances.restart"]
        assert pending.status is ToolCallStatus.PENDING
    async with engine(provider, frozen_clock, seeded_ids, store, "worker-b") as b:
        frozen_clock.advance(timedelta(seconds=31))  # the dead worker's lease expires
        report = await b.sweepers.run_once()
        traversal_id = crashed.id
        view = await b.runtime.get(traversal_id)
        rows = await b.rows(traversal_id)
    assert report.recovered == 1
    assert view is not None
    assert view.status is TraversalStatus.COMPLETED
    assert view.outcome == "REQUESTED"
    (write,) = [row for row in rows if row.operation == "instances.restart"]
    assert write.status is ToolCallStatus.CONFIRMED
    assert write.reconciled_at is not None
    assert len(provider.restarts) == 1
    assert write.idempotency_key is not None
    assert len(operations_under(provider, write.idempotency_key)) == 1


async def test_write_timeout_is_reconciled_and_a_read_timeout_is_retried(
    provider: Provider, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    provider.mock.faults.replace(
        [
            FaultRule(operation="accounts.find", kind=FaultKind.TIMEOUT),
            FaultRule(operation="instances.restart", kind=FaultKind.TIMEOUT),
        ]
    )
    store = MemoryStore()
    async with engine(provider, frozen_clock, seeded_ids, store, "worker-a") as e:
        started = await e.start(await e.open_case())
        view = await e.runtime.get(started.traversal_id)
        rows = {row.operation: row for row in await e.rows(started.traversal_id)}
    assert view is not None
    assert view.outcome == "REQUESTED"
    assert rows["accounts.find"].attempts == 2
    write = rows["instances.restart"]
    assert write.status is ToolCallStatus.CONFIRMED
    assert write.reconciled_at is not None
    assert write.idempotency_key is not None
    assert len(provider.restarts) == 1
    assert len(operations_under(provider, write.idempotency_key)) == 1


class ActThenBug:
    """The core `ACT`, except that the visit raises after the write has been recorded: the
    wake fails every time, the write is already done."""

    spec: ClassVar[type[NodeSpecBase]] = ActSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        delegate = core_executor_registry().get(spec)
        assert delegate is not None
        await delegate.execute(spec, ctx)
        raise RuntimeError("bug after the write")


async def test_an_idempotent_write_is_not_resent_after_the_limit(
    provider: Provider, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    """Repeated failed wakes replay the recorded write (never a second call) and,
    at `max_wake_failures`, the traversal fails; later sweeps touch the provider no more."""
    store = MemoryStore()
    executors = core_executor_registry().with_overrides([ActThenBug()])
    async with engine(provider, frozen_clock, seeded_ids, store, "worker-a", executors) as e:
        case = await e.open_case()
        with pytest.raises(RuntimeError):
            await e.start(case)
        async with e.container.uow_factory() as uow:
            found = await uow.traversals.find_open(case, "toy_restart")
        assert found is not None
        for _ in range(5):
            frozen_clock.advance(timedelta(seconds=31))
            await e.sweepers.run_once()
        view = await e.runtime.get(found.id)
        rows = await e.rows(found.id)
    max_failures = e.container.settings.runtime.max_wake_failures
    assert view is not None
    assert view.status is TraversalStatus.FAILED
    assert len(provider.restarts) <= max_failures
    assert len(provider.restarts) == 1
    (write,) = [row for row in rows if row.operation == "instances.restart"]
    assert write.status is ToolCallStatus.CONFIRMED
