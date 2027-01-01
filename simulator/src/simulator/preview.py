"""The simulator's `PreviewWorlds`: one isolated, interactive world per
preview session.

Loaded by the engine from `RE_BUILDER__PREVIEW_WORLDS=simulator.preview:create` (the engine
never imports the simulator). A world is built the way a scenario-check world is
(`checker.py`), and kept open for the life of the preview:
- `StoredGraphs(rows, active)`: the rows and active pointers the engine collected and
  validated, stored under the world's own tenant in a fresh memory store;
- the tenant's in-process mock and its connector on that mock (`simulator.provider`); the tool
  gateway holds that connector and the built-in engine connector only (`harness_settings`
  configures no connector factory), so no configured live connector is ever reached, for
  READ operations as well as ACT;
- a `FrozenClock` starting at the creation time, moved only by `advance`;
- real Gemini with the engine's model settings.

The fixture, the customer (`user_key`), event sources and statuses are the mock's: the engine
passes them through as opaque strings.
"""

import zlib
from datetime import UTC, datetime

import httpx

from engine.application.builder.ports import (
    EventSourceOption,
    PreviewOptions,
    WorldRefused,
    WorldSpec,
)
from engine.application.builder.results import RefusalCode
from engine.domain.clock import Clock, FrozenClock, SystemClock
from engine.graph.compiled import GraphRef
from engine.settings import ModelSettings, Settings
from simulator.checker import pin_installed, take_over_special
from simulator.harness.config import HarnessConfig
from simulator.harness.engine import (
    ENGINE_URL,
    EngineWorldFactory,
    StoredGraphs,
    harness_settings,
)
from simulator.harness.world import Contact
from simulator.preview_world import SimulatorPreviewWorld, outbox_duty
from simulator.provider import MockWorld, TenantProvider, configured_provider

PREVIEW_TENANT = "preview"
CHANNELS = ("web", "whatsapp", "cli")
"""Channels a preview customer can write on (the conversation layer's channel names)."""
ID_SEED_MASK = (1 << 31) - 1


def create(settings: Settings) -> "SimulatorPreviewWorlds":
    """The `RE_BUILDER__PREVIEW_WORLDS` factory: the engine passes its settings, whose model
    settings (the key and the tiers) and feed size the worlds use."""
    return SimulatorPreviewWorlds(models=settings.models, feed_limit=settings.web.feed_limit)


class SimulatorPreviewWorlds:
    def __init__(
        self,
        *,
        models: ModelSettings,
        feed_limit: int = 200,
        clock: Clock | None = None,
        provider: TenantProvider | None = None,
    ) -> None:
        self._provider = provider or configured_provider()
        self._models = models
        self._feed_limit = feed_limit
        self._clock = clock or SystemClock()
        """Only for the throwaway mock that lists the options; a world runs on its own
        frozen clock from `WorldSpec.start_at`."""
        self._options: PreviewOptions | None = None

    async def options(self) -> PreviewOptions:
        """Channels, the mock's fixtures and customers, and the events it can send (read
        once from a throwaway mock)."""
        if self._options is None:
            self._options = await _mock_options(self._provider, self._clock.now())
        return self._options

    async def open(self, spec: WorldSpec) -> SimulatorPreviewWorld | WorldRefused:
        if spec.channel not in CHANNELS:
            return WorldRefused(
                f"channel {spec.channel!r} is not offered (use one of {', '.join(CHANNELS)})",
                RefusalCode.REFUSED,
            )
        factory = self._factory(spec)
        loaded = await factory.preload()
        unloaded = set(loaded.broken) | set(loaded.missing_subgraph)
        needed = {spec.installed_as, *(f"{gid}@{v}" for gid, v in spec.active.items())}
        if unloaded & needed:
            return WorldRefused(
                f"{', '.join(sorted(unloaded & needed))} did not load in the preview world "
                "(it does not compile, or a version it calls is missing); validate the graph "
                "and the versions it calls"
            )
        world = await factory.build(spec.preview_id)
        try:
            refused = await world.mock.load_fixture(spec.inline_fixture or spec.fixture)
            if refused is not None:
                await world.aclose()
                return WorldRefused(refused.reason, RefusalCode.REFUSED)
            fixture_id = None if spec.inline_fixture is not None else spec.fixture
            user_key = (
                spec.user_key
                or await _first_customer(world.mock, fixture_id)
                or self._provider.unknown_contact
            )
            world.contact = Contact(spec.channel, user_key)
            world.extra_duties = (outbox_duty(world, spec.channel),)
        except BaseException:
            await world.aclose()
            raise
        assert world.engine is not None, "the harness world always has its engine"
        return SimulatorPreviewWorld(
            world,
            engine=world.engine,
            feed_limit=self._feed_limit,
            start_intent=spec.start_intent,
        )

    def _factory(self, spec: WorldSpec) -> EngineWorldFactory:
        installed = GraphRef.parse(spec.installed_as)
        config = HarnessConfig(
            graph_under_test=installed.id if installed else spec.installed_as,
            start_at=spec.start_at.astimezone(UTC),
            id_seed=_seed(spec.preview_id),
            provider=self._provider,
        )
        base = harness_settings(config)
        # The world's own tenant, never the live one.
        settings = base.model_copy(
            update={
                "models": self._models,
                "runtime": base.runtime.model_copy(update={"tenant_id": PREVIEW_TENANT}),
            }
        )
        active = spec.active
        if installed is not None:
            settings = pin_installed(settings, installed.id, installed.version)
            settings, active = take_over_special(
                settings, spec.rows, active, installed.id, installed.version
            )
        return EngineWorldFactory(
            config,
            graphs=StoredGraphs(spec.rows, active),
            settings=settings,
            configure_logs=False,
        )


async def _first_customer(mock: MockWorld, fixture: str | None) -> str | None:
    """The first customer of `fixture` (of every loaded fixture when None)."""
    for customer in await mock.customers():
        if fixture is None or customer.fixture == fixture:
            return customer.user_key
    return None


async def _mock_options(provider: TenantProvider, now: datetime) -> PreviewOptions:
    async with httpx.AsyncClient(base_url=ENGINE_URL) as unused_engine:
        mock = provider.open_mock(
            clock=FrozenClock(now), engine_url=ENGINE_URL, engine_http=unused_engine
        )
        try:
            fixtures = tuple(await mock.world.fixtures())
            customers = tuple(await mock.world.customers())
        finally:
            await mock.aclose()
    return PreviewOptions(
        channels=CHANNELS,
        fixtures=fixtures,
        customers=customers,
        event_sources=tuple(
            EventSourceOption(name=name, statuses=statuses)
            for name, statuses in provider.event_statuses.items()
        ),
    )


def _seed(preview_id: str) -> int:
    """A per-preview id seed, so two worlds never mint the same ids."""
    return zlib.crc32(preview_id.encode()) & ID_SEED_MASK
