"""Connected tests: the tenant's connector on its configured API, isolated from everything
else. The transport here is a stand-in, so nothing leaves the process."""

from dataclasses import replace

import httpx
import pytest
from pydantic import AnyHttpUrl, SecretStr

from connectors_gpucloud.connector import GpuCloudConnector
from connectors_gpucloud.settings import GpuCloudSettings
from engine.application.builder.ports import WorldRefused
from engine.domain.clock import SystemClock
from engine.graph.tools import builtin_tools
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.settings import KafkaSettings, TracingSettings
from engine.tools.results import CallScope, Success
from simulator.connected import ConnectedBackendWorlds, ConnectedState
from simulator.tenants.gpucloud import GpuCloudLiveBackend, provider
from tests.conftest import make_settings
from tests.simulator.preview.conftest import TOY_GRAPHS, texts, world_spec

API = "http://api.invalid"


def reject_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"no call belongs in this test: {request.url}")


def adapter(
    transport: httpx.AsyncBaseTransport | None = None, **settings: object
) -> ConnectedBackendWorlds:
    return ConnectedBackendWorlds(
        settings=make_settings().model_copy(update=settings),
        backend=GpuCloudLiveBackend(
            GpuCloudSettings(
                _env_file=None, base_url=AnyHttpUrl(API), api_token=SecretStr("unit-test-token")
            )
        ),
        extension_hook=provider.extension_hook,
        clock=SystemClock(),
        transport=transport or httpx.MockTransport(reject_network),
    )


async def test_options_offer_the_tools_and_nothing_of_the_mock() -> None:
    options = await adapter().options()

    assert options.supported_tools == tuple(
        sorted(
            {
                *(op.name for op in GpuCloudConnector.operation_specs() if op.graph_visible),
                *(tool.name for tool in builtin_tools()),
            }
        )
    )
    assert options.channels == ("web",)
    assert (options.fixtures, options.customers, options.event_sources) == ((), (), ())


async def test_a_world_is_isolated_and_calls_the_configured_api() -> None:
    requests: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": []})

    worlds = adapter(
        httpx.MockTransport(reply),
        tracing=TracingSettings(enabled=True),
        kafka=KafkaSettings(enabled=True),
    )
    world = await worlds.open(
        world_spec(
            TOY_GRAPHS, "toy_survey@1", fixture=None, user_key="key", start_intent="toy_survey"
        )
    )
    assert not isinstance(world, WorldRefused), world
    try:
        state = world._world
        assert isinstance(state, ConnectedState)
        assert state.container.settings.tracing.enabled is False
        assert state.container.settings.kafka.enabled is False
        assert isinstance(state.clock, SystemClock)
        assert not hasattr(world, "advance")
        assert not hasattr(world, "post_event")
        async with state.uow_factory() as uow:
            assert isinstance(uow, MemoryUnitOfWork)
        packages = sorted(c.package for c in world._engine.tools.connectors)
        assert packages == ["engine", "gpucloud"]

        result = await world._engine.tools.gateway.call("capacity.list", {}, CallScope())
        assert isinstance(result, Success), result
        [sent] = requests
        assert str(sent.url).startswith(API)
        assert sent.headers["Authorization"] == "Bearer unit-test-token"

        feed = await world.start()
        assert not isinstance(feed, WorldRefused)
        assert any("What is your name" in text for text in texts(feed))
        assert world.model_calls == 0
    finally:
        await world.aclose()


@pytest.mark.parametrize(
    "extra", [{"fixture": "healthy"}, {"user_key": None}, {"user_key": " "}, {"channel": "cli"}]
)
async def test_mock_options_and_an_implicit_contact_are_refused(
    extra: dict[str, str | None],
) -> None:
    spec = world_spec(TOY_GRAPHS, "toy_survey@1", fixture=None, user_key="key")

    result = await adapter().open(replace(spec, **extra))  # type: ignore[arg-type]

    assert isinstance(result, WorldRefused)


async def test_an_unsupported_tool_is_refused_before_any_call() -> None:
    spec = world_spec(TOY_GRAPHS, "toy_survey@1", fixture=None, user_key="key")
    row = next(row for row in spec.rows if row.graph_id == "toy_survey")
    changed = replace(row, spec={**row.spec, "nodes": {"unsafe": {"tool": "refunds.create"}}})

    result = await adapter().open(replace(spec, rows=(changed,)))

    assert isinstance(result, WorldRefused)
    assert "refunds.create" in result.reason
