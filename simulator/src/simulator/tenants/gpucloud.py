"""Akasha Compute (fictional) in the simulator: `connectors_gpucloud` on `mock_gpucloud`.

An `event` entry never carries a hand-made webhook body: the mock ends the operation in its
own records and sends the signed callback itself, so what the engine receives and what
`instances.get_operation` answers always agree.

- `event: {source: instance_operation, key: $operation.operation_id, status: SUCCEEDED}`
  ends a restart and sends the callback (`FAILED` likewise).
- with `mode: settle` it ends without a callback, as when the callback is lost.
- `fault: {tool, kind}` takes the mock's kinds: `error`, `lost_reply`, `timeout`.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Final

import httpx
from pydantic import AnyHttpUrl, JsonValue, SecretStr

from connectors_gpucloud.connector import GpuCloudConnector, build_connector
from connectors_gpucloud.models import FINAL_STATUSES, OperationStatus
from connectors_gpucloud.operations.restarts import INSTANCE_OPERATION_SOURCE
from connectors_gpucloud.settings import GpuCloudSettings
from engine.application.builder.generation import StatusControl
from engine.application.builder.ports import CustomerOption, FixtureOption, InlineFixture
from engine.domain.clock import Clock
from engine.tools.sdk import Connector, OperationSpec
from mock_gpucloud.app import create_app
from mock_gpucloud.config import DEV_CALLBACK_SECRET, MockSettings
from mock_gpucloud.control import FixtureInfo, ScenarioInfo, StateSnapshot
from mock_gpucloud.faults import FaultKind
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.provider import LiveBackend, MockBackend
from simulator.spec import FaultSpec

MOCK_URL: Final = "http://mock-gpucloud.sim"
SECRET_NAME: Final = "RE_SECRET_INSTANCE_OPERATION"
STATUSES: Final = tuple(status.value for status in FINAL_STATUSES)
UNKNOWN_CONTACT: Final = "5550100099"
NEVER_EXPIRES_S: Final = 365 * 24 * 3600
"""A restart stays in progress until something ends it."""

_CREATED: Final[Mapping[str, Callable[[StateSnapshot], int]]] = {
    "operations": lambda state: len(state.operations),
    "tickets": lambda state: len(state.tickets),
    "quota_requests": lambda state: len(state.quota_requests),
    "feedback": lambda state: len(state.feedback),
}


class GpuCloudMockWorld:
    """`MockWorld` over the mock's control API."""

    def __init__(self, control: httpx.AsyncClient) -> None:
        self._control = control
        self._loaded: dict[str, int] = {}
        self.fixture_label: str | None = None

    async def load_fixture(self, fixture: str | InlineFixture | None) -> ActionFailed | None:
        if isinstance(fixture, InlineFixture):
            return await self.load_fixtures([fixture])
        refused = await self._load({"ids": [fixture or "all"]}, name=fixture or "all")
        if refused is None and fixture is not None:
            info = await self._scenarios()
            self.fixture_label = next(
                (row.summary for row in info.fixtures if row.id == fixture), None
            )
        return refused

    async def load_fixtures(self, fixtures: Sequence[InlineFixture]) -> ActionFailed | None:
        return await self._load(
            {"fixtures": [fixture.to_json() for fixture in fixtures]}, name="inline data"
        )

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        if event.source != INSTANCE_OPERATION_SOURCE:
            return ActionFailed(
                f"unknown event source {event.source!r}; the mock sends "
                f"{INSTANCE_OPERATION_SOURCE!r}"
            )
        if event.payload:
            return ActionFailed(
                f"event payload keys ({', '.join(sorted(event.payload))}) are not supported: "
                "the mock builds the callback from its own records"
            )
        if event.status not in STATUSES:
            return ActionFailed(f"status must be one of {list(STATUSES)}, got {event.status}")
        if event.mode == "settled_hint":
            return ActionFailed(f"{event.source} has no hint events")
        with_callback = event.mode == "deliver"
        response = await self._control.post(
            f"/operation/{event.key}",
            json={"status": event.status, "send_callback": with_callback},
        )
        if response.is_error:
            return ActionFailed(f"operation {event.key}: {_detail(response)}")
        return _refused_delivery(response.json()) if with_callback else None

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None:
        kinds = [kind.value for kind in FaultKind]
        if fault.kind not in kinds:
            return ActionFailed(f"fault kind {fault.kind!r} is not supported (use {kinds})")
        rule = {"operation": fault.tool, "kind": fault.kind, "times": fault.times}
        response = await self._control.post("/faults", json={"faults": [rule], "mode": "append"})
        return (
            ActionFailed(f"fault on {fault.tool}: {_detail(response)}")
            if response.is_error
            else None
        )

    async def created_count(self, kind: str) -> int:
        count = _CREATED.get(kind)
        return count(await self._state()) - self._loaded.get(kind, 0) if count else 0

    async def latest_key(self, source: str) -> str | None:
        if source != INSTANCE_OPERATION_SOURCE:
            return None
        operations = (await self._state()).operations
        return operations[-1].operation_id if operations else None

    async def customers(self) -> Sequence[CustomerOption]:
        response = await self._control.get("/customers")
        response.raise_for_status()
        return [
            CustomerOption(
                fixture=row["fixture"],
                user_key=row["phone"],
                label=row["company"],
                summary=row["summary"],
            )
            for row in response.json()
        ]

    async def fixtures(self) -> Sequence[FixtureOption]:
        refused = await self.load_fixture(None)
        if refused is not None:
            raise RuntimeError(refused.reason)
        return [_option(row) for row in (await self._scenarios()).fixtures]

    async def _load(self, body: Mapping[str, object], *, name: str) -> ActionFailed | None:
        self.fixture_label = None
        response = await self._control.post("/scenario", json=body)
        if response.is_error:
            return ActionFailed(f"mock fixture {name}: {_detail(response)}")
        state = await self._state()
        self._loaded = {kind: count(state) for kind, count in _CREATED.items()}
        return None

    async def _scenarios(self) -> ScenarioInfo:
        response = await self._control.get("/scenario")
        response.raise_for_status()
        return ScenarioInfo.model_validate(response.json())

    async def _state(self) -> StateSnapshot:
        response = await self._control.get("/state")
        response.raise_for_status()
        return StateSnapshot.model_validate(response.json())


class GpuCloudLiveBackend:
    """The real API named by `GPUCLOUD_BASE_URL`; the mock's token is refused."""

    def __init__(self, settings: GpuCloudSettings) -> None:
        if settings.uses_mock_token:
            raise ValueError("Connected tests need GPUCLOUD_BASE_URL and GPUCLOUD_API_TOKEN")
        self._settings = settings

    def operation_specs(self) -> Sequence[OperationSpec]:
        return GpuCloudConnector.operation_specs()

    def connect(
        self, *, clock: Clock, transport: httpx.AsyncBaseTransport | None = None
    ) -> Connector:
        return build_connector(self._settings, transport=transport)


class GpuCloudProvider:
    extension_hook = "connectors_gpucloud.extension:install"
    secrets: Mapping[str, str] = {SECRET_NAME: DEV_CALLBACK_SECRET}
    event_statuses: Mapping[str, tuple[str, ...]] = {INSTANCE_OPERATION_SOURCE: STATUSES}
    unknown_contact = UNKNOWN_CONTACT

    def status_controls(self) -> tuple[StatusControl, ...]:
        return (
            StatusControl(
                source=INSTANCE_OPERATION_SOURCE,
                hint="",  # no hint events
                read_tool="instances.get_operation",
                read_field="status",
                settle_statuses=frozenset(STATUSES),
                pending_status=OperationStatus.IN_PROGRESS.value,
                expires_after_seconds=NEVER_EXPIRES_S,
            ),
        )

    def open_mock(
        self, *, clock: Clock, engine_url: str, engine_http: httpx.AsyncClient
    ) -> MockBackend:
        settings = MockSettings(
            _env_file=None,
            engine_url=engine_url,
            public_url=MOCK_URL,
            allowed_hosts=[AnyHttpUrl(MOCK_URL).host or ""],
            callback_secret=SecretStr(self.secrets[SECRET_NAME]),
            restart_finishes_after_s=None,  # only an `event` entry ends a restart
            timeout_hang_s=0,
            scenarios=[],
        )
        app = create_app(settings, clock=clock, http_client=engine_http)
        transport = httpx.ASGITransport(app=app)
        control = httpx.AsyncClient(transport=transport, base_url=f"{MOCK_URL}/_control")
        connector = build_connector(
            GpuCloudSettings(
                _env_file=None, base_url=AnyHttpUrl(MOCK_URL), api_token=settings.api_token
            ),
            transport=transport,
        )
        return MockBackend(
            world=GpuCloudMockWorld(control), connector=connector, aclose=control.aclose
        )

    def live_backend(self) -> LiveBackend:
        return GpuCloudLiveBackend(GpuCloudSettings())


provider = GpuCloudProvider()


def _option(row: FixtureInfo) -> FixtureOption:
    return FixtureOption(
        id=row.id,
        title=row.description,
        summary=row.summary,
        intents=tuple(row.covers.intents),
        tools=tuple(row.covers.tools),
    )


def _refused_delivery(deliveries: list[dict[str, JsonValue]]) -> ActionFailed | None:
    """The first callback the engine did not accept."""
    for row in deliveries:
        code = row.get("status_code")
        if not isinstance(code, int) or not 200 <= code < 300:
            reason = row.get("error") or f"HTTP {code}"
            return ActionFailed(f"the engine refused the {row.get('source')} callback: {reason}")
    return None


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    detail = body.get("detail") if isinstance(body, dict) else None
    return f"HTTP {response.status_code}: {detail or body}"
