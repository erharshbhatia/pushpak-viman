"""Connected tests: a saved graph against the tenant's real API, never its mock.

The graph and the harness run in fresh memory repositories; only the tenant's connector
reaches the outside, at the address the server is configured with (`LiveBackend`).
"""

from dataclasses import dataclass
from typing import cast

import httpx

from engine.application.builder.ports import PreviewOptions, WorldRefused, WorldSpec
from engine.application.builder.world import subgraph_refs
from engine.bootstrap import (
    Container,
    ConversationEngine,
    build_container,
    build_conversation_engine,
    build_graph_loader,
    load_extension_hook,
)
from engine.conversation.reader import Reader
from engine.domain.clock import Clock, SystemClock
from engine.domain.ids import UuidV7Generator
from engine.domain.values import JsonValue
from engine.graph.registry import GraphRegistry
from engine.graph.tools import builtin_tools
from engine.models.audit_store import RepositoryModelCallRecorder
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.runtime.durable.sweepers import Sweepers
from engine.settings import (
    CustomerContextSettings,
    EventSettings,
    KafkaSettings,
    RuntimeSettings,
    Settings,
    ToolSettings,
    TracingSettings,
)
from engine.tools.sdk import Connector
from simulator.checker import pin_installed, take_over_special
from simulator.harness.engine import StoredGraphs
from simulator.harness.models import CountingModelRecorder, ModelUse
from simulator.harness.settle import settle
from simulator.harness.tracker import TraversalTracker
from simulator.harness.world import Contact
from simulator.preview_world import InteractiveTestWorld, outbox_duty
from simulator.provider import LiveBackend, configured_provider

CHANNELS = ("web",)


def create(settings: Settings) -> "ConnectedBackendWorlds":
    """Only bootstrap calls this opt-in factory; endpoints never come from HTTP requests."""
    provider = configured_provider()
    return ConnectedBackendWorlds(
        settings=settings,
        backend=provider.live_backend(),
        extension_hook=provider.extension_hook,
    )


def _tools(value: JsonValue) -> set[str]:
    if isinstance(value, dict):
        names = {value["tool"]} if isinstance(value.get("tool"), str) else set()
        return cast(set[str], names) | set().union(*(_tools(child) for child in value.values()))
    if isinstance(value, list):
        return set().union(*(_tools(child) for child in value))
    return set()


def _target_tools(spec: WorldSpec) -> set[str]:
    """Validate routed target/dependencies; retain pinned safety graphs in the world.

    Special graphs can preempt, but their unregistered tools fail NOT_READY in the gateway;
    they never widen what the connected backend offers.
    """
    rows = {f"{row.graph_id}@{row.version}": row for row in spec.rows}
    pending = {spec.installed_as, *(f"{key}@{version}" for key, version in spec.active.items())}
    seen: set[str] = set()
    tools: set[str] = set()
    while pending:
        ref = pending.pop()
        if ref in seen:
            continue
        seen.add(ref)
        row = rows.get(ref)
        if row is not None:
            tools.update(_tools(dict(row.spec)))
            pending.update(str(child) for child in subgraph_refs(row.spec))
    return tools


@dataclass(kw_only=True)
class ConnectedState:
    container: Container
    engine: ConversationEngine
    clock: Clock
    tracker: TraversalTracker
    model_use: ModelUse
    contact: Contact

    @property
    def uow_factory(self) -> UnitOfWorkFactory:
        return self.container.uow_factory

    @property
    def sweepers(self) -> Sweepers:
        return self.engine.runtime.sweepers

    async def settle(self) -> None:
        await settle(
            self.sweepers, self.uow_factory, extra=(outbox_duty(self, self.contact.channel),)
        )

    async def aclose(self) -> None:
        try:
            await self.engine.aclose()
        finally:
            await self.container.aclose()


class ConnectedBackendWorlds:
    """Implements ConnectedTestWorlds, never PreviewWorlds. Real time, no mock controls."""

    def __init__(
        self,
        *,
        settings: Settings,
        backend: LiveBackend,
        extension_hook: str,
        clock: Clock | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        reader: Reader | None = None,
    ) -> None:
        self._settings = settings
        self._backend = backend
        self._extension_hook = extension_hook
        self._clock = clock or SystemClock()
        # Injectable through composition/tests only, never through HTTP requests or environment.
        self._transport = transport
        self._reader = reader

    async def options(self) -> PreviewOptions:
        return PreviewOptions(
            channels=CHANNELS, supported_tools=tuple(sorted(self._supported_tools()))
        )

    def _supported_tools(self) -> set[str]:
        return {
            *(op.name for op in self._backend.operation_specs() if op.graph_visible),
            *(tool.name for tool in builtin_tools()),
        }

    async def open(self, spec: WorldSpec) -> InteractiveTestWorld | WorldRefused:
        if spec.channel not in CHANNELS:
            return WorldRefused("Connected backend tests currently support the web channel only")
        if spec.fixture is not None or spec.inline_fixture is not None:
            return WorldRefused("Connected backend tests do not accept mock fixtures")
        if not spec.user_key or not spec.user_key.strip():
            return WorldRefused("Connected backend tests require an explicit customer channel key")
        unsupported = _target_tools(spec) - self._supported_tools()
        if unsupported:
            return WorldRefused(
                "Connected backend tests do not support tools: " + ", ".join(sorted(unsupported))
            )
        settings = self._settings.model_copy(
            update={
                "tools": ToolSettings(extension_hooks=[self._extension_hook], connectors=[]),
                "runtime": RuntimeSettings(
                    tenant_id="connected-test", busy_wait_s=0.0, wake_concurrency=1
                ),
                "conversation": self._settings.conversation.model_copy(
                    update={
                        "customer_context": CustomerContextSettings(),
                    }
                ),
                "events": EventSettings(secrets={}),
                "kafka": KafkaSettings(enabled=False),
                "tracing": TracingSettings(enabled=False),
            }
        )
        installed_id, _, installed_version = spec.installed_as.rpartition("@")
        settings = pin_installed(settings, installed_id, int(installed_version))
        settings, active = take_over_special(
            settings, spec.rows, spec.active, installed_id, int(installed_version)
        )
        use = ModelUse()
        recorder = CountingModelRecorder(use=use)
        container = build_container(
            settings,
            clock=self._clock,
            ids=UuidV7Generator(self._clock),
            persistence="memory",
            configure_logs=False,
            model_recorder=recorder,
        )
        recorder.inner = RepositoryModelCallRecorder(
            uow_factory=container.uow_factory,
            ids=container.ids,
            clock=container.clock,
        )
        connector: Connector | None = None
        engine: ConversationEngine | None = None
        try:
            await StoredGraphs(spec.rows, active).store(container)
            graphs = GraphRegistry()
            loaded = await build_graph_loader(
                container, graphs, extension_hooks=[load_extension_hook(self._extension_hook)]
            ).load()
            unavailable = set(loaded.broken) | set(loaded.missing_subgraph)
            needed = {
                spec.installed_as,
                *(f"{key}@{version}" for key, version in active.items()),
            }
            if unavailable & needed:
                await container.aclose()
                return WorldRefused("The connected test target or a required graph did not load")
            connector = self._backend.connect(clock=self._clock, transport=self._transport)
            tracker = TraversalTracker()
            engine = build_conversation_engine(
                container,
                graphs,
                connectors=[connector],
                outcome_observer=tracker,
                owner="connected-test",
                reader=self._reader,
            )
            state = ConnectedState(
                container=container,
                engine=engine,
                clock=self._clock,
                tracker=tracker,
                model_use=use,
                contact=Contact(spec.channel, spec.user_key),
            )
            return InteractiveTestWorld(
                state,
                engine=engine,
                feed_limit=settings.web.feed_limit,
                start_intent=spec.start_intent,
            )
        except BaseException:
            try:
                if engine is not None:
                    await engine.aclose()
                elif connector is not None:
                    await connector.aclose()
            finally:
                await container.aclose()
            raise
