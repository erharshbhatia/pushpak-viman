"""The simulator's tenant boundary: everything a scenario world needs from one business.

The harness, the previews, the checker and the evals know the engine and these protocols
only. A tenant implements `TenantProvider` once (its connector on its mock backend, the mock's
controls, and what its events are called) and is chosen by `SIM_PROVIDER`
(`package.module:attribute`), or in code through `HarnessConfig.provider`. The bundled one is
`simulator.tenants.gpucloud`.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from typing import Final, Protocol, cast

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from engine.application.builder.generation import StatusControl
from engine.application.builder.ports import CustomerOption, FixtureOption, InlineFixture
from engine.domain.clock import Clock
from engine.tools.sdk import Connector, OperationSpec
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.spec import FaultSpec

DEFAULT_PROVIDER: Final = "simulator.tenants.gpucloud:provider"


class MockWorld(Protocol):
    """The controls of a tenant's mock backend, as one scenario uses them."""

    fixture_label: str | None
    """A plain sentence about the loaded fixture, for reports; None when there is none."""

    async def load_fixture(self, fixture: str | InlineFixture | None) -> ActionFailed | None:
        """Reset the mock and load a fixture: a bundled id, inline data, or all when None."""
        ...

    async def load_fixtures(self, fixtures: Sequence[InlineFixture]) -> ActionFailed | None:
        """Reset the mock and load these together."""
        ...

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        """Make the mock apply the event to its records and send the engine its callback."""
        ...

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None: ...

    async def created_count(self, kind: str) -> int:
        """Records of `kind` created since the fixture was loaded; 0 for an unknown kind."""
        ...

    async def latest_key(self, source: str) -> str | None:
        """The newest record an event of `source` can be about, if any."""
        ...

    async def customers(self) -> Sequence[CustomerOption]:
        """The customers of the loaded fixtures."""
        ...

    async def fixtures(self) -> Sequence[FixtureOption]:
        """Every bundled fixture (loads them all)."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class MockBackend:
    """A running in-process mock, and the tenant's connector talking to it."""

    world: MockWorld
    connector: Connector
    aclose: Callable[[], Awaitable[None]]


class LiveBackend(Protocol):
    """The tenant's real API, for connected tests (never a mock)."""

    def operation_specs(self) -> Sequence[OperationSpec]:
        """The operations a connected test may use."""
        ...

    def connect(
        self, *, clock: Clock, transport: httpx.AsyncBaseTransport | None = None
    ) -> Connector: ...


class TenantProvider(Protocol):
    @property
    def extension_hook(self) -> str:
        """The connector's graph extension hook, `package.module:function`."""
        ...

    @property
    def secrets(self) -> Mapping[str, str]:
        """`RE_SECRET_*` name → the development value the mock signs its callbacks with."""
        ...

    @property
    def event_statuses(self) -> Mapping[str, tuple[str, ...]]:
        """Event source → the statuses the mock can send."""
        ...

    @property
    def unknown_contact(self) -> str:
        """The number a scenario writes from when it names none: no fixture has it."""
        ...

    def status_controls(self) -> tuple[StatusControl, ...]:
        """How generated scenarios settle a record without its callback."""
        ...

    def open_mock(
        self, *, clock: Clock, engine_url: str, engine_http: httpx.AsyncClient
    ) -> MockBackend:
        """A fresh mock on `clock` that posts its callbacks to the engine through
        `engine_http`. Nothing is loaded yet."""
        ...

    def live_backend(self) -> LiveBackend:
        """The configured real API; raises `ValueError` when it cannot be used."""
        ...


class SimulatorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIM_", env_file=".env", extra="ignore")

    provider: str = Field(
        default=DEFAULT_PROVIDER, description="The tenant's provider, `package.module:attribute`"
    )


@cache
def load_provider(path: str) -> TenantProvider:
    module, _, attribute = path.partition(":")
    if not module or not attribute:
        raise ValueError(f"SIM_PROVIDER must look like 'package.module:attribute', got {path!r}")
    return cast(TenantProvider, getattr(import_module(module), attribute))


def configured_provider() -> TenantProvider:
    return load_provider(SimulatorSettings().provider)
