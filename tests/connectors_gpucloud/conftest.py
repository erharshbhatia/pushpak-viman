"""The connector talking to the in-process mock API, on a frozen clock."""

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI

from connectors_gpucloud.connector import GpuCloudConnector, build_connector
from connectors_gpucloud.settings import GpuCloudSettings
from engine.domain.clock import FrozenClock
from mock_gpucloud.app import create_app
from mock_gpucloud.config import MockSettings


def mock_settings(*scenarios: str) -> MockSettings:
    return MockSettings(
        _env_file=None,
        scenarios=list(scenarios) or ["all"],
        restart_finishes_after_s=None,
        timeout_hang_s=0,
    )


@dataclass(frozen=True, slots=True)
class World:
    app: FastAPI
    connector: GpuCloudConnector
    control: httpx.AsyncClient

    async def fault(self, operation: str, kind: str) -> None:
        rule = {"operation": operation, "kind": kind}
        (await self.control.post("/faults", json={"faults": [rule]})).raise_for_status()


@pytest.fixture
async def world(frozen_clock: FrozenClock) -> AsyncIterator[World]:
    app = create_app(mock_settings(), clock=frozen_clock)
    transport = httpx.ASGITransport(app=app)
    connector = build_connector(GpuCloudSettings(_env_file=None), transport=transport)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1:8081/_control"
    ) as control:
        yield World(app, connector, control)
    await connector.aclose()


type HandlerConnector = Callable[
    [Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]], GpuCloudConnector
]


@pytest.fixture
def connector_on() -> HandlerConnector:
    """A connector whose replies the test writes itself."""

    def build(
        handler: Callable[[httpx.Request], Coroutine[None, None, httpx.Response]],
    ) -> GpuCloudConnector:
        return build_connector(
            GpuCloudSettings(_env_file=None), transport=httpx.MockTransport(handler)
        )

    return build
