"""Builds one scenario's world from the engine's own composition root (`engine.bootstrap`).

Graphs go through the same path as in production: a `GraphSeed` writes them into
each scenario's fresh store, then the database-backed loader loads them. `rengine sim run`
uses `ImportedGraphs`: the graphs directory is validated once per session (`plan_import`) and
imported per scenario with `--activate` semantics. A scenario check
(`simulator/checker.py`) uses `StoredGraphs`: given published rows and active pointers.

Per scenario: a `FrozenClock` at the configured start, seeded UUIDv7 ids, a container on the
throwaway Postgres (emptied first) or a fresh memory store, the stored graphs, the tool
gateway with the tenant's connector on its in-process mock (`simulator.provider`), the durable
runtime (its outcome listener wrapped by the `TraversalTracker`), the webhook router the mock
posts its signed callbacks to over ASGI, and the conversation layer the customer talks
to. The mock's clock is the same `FrozenClock` plus the mock's own offset, so `advance` moves
both.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import SecretStr

from engine.application.builder.importing import ImportPlan, plan_import
from engine.application.builder.loader import LoadReport
from engine.bootstrap import (
    Container,
    build_container,
    build_conversation_engine,
    build_event_intake,
    build_graph_importer,
    build_graph_loader,
    build_graph_validation_env,
    build_model_chain,
    load_extension_hook,
    reset_database,
)
from engine.conversation.choice_check import ModelChoiceCheck
from engine.conversation.lines import ConfiguredLines
from engine.conversation.placement import NoPlacer
from engine.conversation.reader import ReadingBudget, TurnReader
from engine.conversation.value_reading import NoValueReader
from engine.domain.clock import FrozenClock
from engine.domain.graph_record import PublishedGraph
from engine.domain.ids import seeded_id_generator
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.webhooks import create_webhook_router
from engine.graph.extensions import GraphExtensionHook
from engine.graph.registry import GraphRegistry
from engine.models.audit_store import RepositoryModelCallRecorder
from engine.observability.logging import configure_logging
from engine.runtime.port import GraphRuntime
from engine.settings import (
    DatabaseSettings,
    EventSettings,
    LoggingSettings,
    RuntimeSettings,
    Settings,
    ToolSettings,
    TracingSettings,
)
from simulator.harness.chat import EngineChat
from simulator.harness.config import HarnessConfig
from simulator.harness.expected_choice import ScenarioChoiceCheck
from simulator.harness.expected_reading import ScenarioReader
from simulator.harness.faults import VisitFaults
from simulator.harness.models import CountingModelRecorder, ModelUse
from simulator.harness.start_inputs import ScenarioStartInputs
from simulator.harness.tracker import TraversalTracker
from simulator.harness.world import Contact, World

ENGINE_URL = "http://engine.sim"

IMPORT_ACTOR = "simulator"


class GraphSeed(Protocol):
    """Writes the graphs of one scenario's world into its fresh store."""

    async def store(self, container: Container) -> None: ...


@dataclass(frozen=True, slots=True)
class ImportedGraphs:
    """`rengine graph import <graphs_dir> --activate` of a validated directory."""

    plan: ImportPlan

    async def store(self, container: Container) -> None:
        result = await build_graph_importer(container).apply(
            self.plan, actor=IMPORT_ACTOR, activate=True
        )
        if not result.ok:
            failed = [o for o in result.outcomes if o.is_failure]
            raise ValueError(f"graphs did not import: {[(o.ref, o.detail) for o in failed]}")


@dataclass(frozen=True, slots=True)
class StoredGraphs:
    """Published rows as they are (a check world) and the active version of each
    root graph id in `active`."""

    rows: tuple[PublishedGraph, ...]
    active: Mapping[str, int] = field(default_factory=dict)

    async def store(self, container: Container) -> None:
        """Write the rows under the world's own tenant (the tenant its loader reads)."""
        tenant = container.settings.runtime.tenant_id
        now = container.clock.now()
        async with container.uow_factory() as uow:
            for row in self.rows:
                await uow.graphs.publish(replace(row, tenant_id=tenant))
            for graph_id, version in sorted(self.active.items()):
                await uow.active_graphs.set(tenant, graph_id, version, now=now, by=IMPORT_ACTOR)
            await uow.commit()


@dataclass(frozen=True, slots=True)
class _Base:
    """What every scenario shares: settings, the graphs to store, and the registry the loader
    fills (compiled graphs are reused across scenarios; the active map is reloaded from each
    scenario's store)."""

    settings: Settings
    seed: GraphSeed
    graphs: GraphRegistry


class EngineWorldFactory:
    def __init__(
        self,
        config: HarnessConfig,
        *,
        graphs: GraphSeed | None = None,
        settings: Settings | None = None,
        configure_logs: bool = True,
    ) -> None:
        """`graphs` defaults to importing `config.graphs_dir`; `settings` to
        `harness_settings(config)`. A process that already configured its logging (the
        worker running scenario checks) passes `configure_logs=False`."""
        self._config = config
        chosen = settings or harness_settings(config)
        if configure_logs:
            configure_logging(chosen.logging)
        if graphs is None:
            if config.graphs_dir is None:
                raise ValueError("HarnessConfig.graphs_dir is required without a graph seed")
            graphs = ImportedGraphs(validated_graphs(config.graphs_dir, graph_hooks(config)))
        self._base = _Base(settings=chosen, seed=graphs, graphs=GraphRegistry())
        self.model_use: dict[str, ModelUse] = {}

    @property
    def model_configured(self) -> bool:
        return self._base.settings.models.google_api_key is not None

    @property
    def graphs(self) -> GraphRegistry:
        return self._base.graphs

    async def preload(self) -> LoadReport:
        """Store and load the graphs once in a throwaway memory store, before any scenario:
        what the loader compiled, left out (`broken`), and activated. The compiled graphs
        stay in the shared registry for the scenarios."""
        container = build_container(
            self._base.settings,
            clock=FrozenClock(self._config.start_at),
            ids=seeded_id_generator(FrozenClock(self._config.start_at), seed=self._config.id_seed),
            persistence="memory",
            configure_logs=False,
        )
        try:
            return await self._store_graphs(container)
        finally:
            await container.aclose()

    async def build(self, scenario_id: str) -> World:
        config, settings = self._config, self._base.settings
        clock = FrozenClock(config.start_at)
        use = self.model_use.setdefault(scenario_id, ModelUse())
        recorder = CountingModelRecorder(use=use)
        container = build_container(
            settings,
            clock=clock,
            ids=seeded_id_generator(clock, seed=config.id_seed),
            persistence="postgres" if config.database_url else "memory",
            configure_logs=False,
            model_recorder=recorder,
        )
        recorder.inner = RepositoryModelCallRecorder(
            uow_factory=container.uow_factory, ids=container.ids, clock=container.clock
        )
        try:
            if config.database_url:
                await reset_database(container)
            await self._store_graphs(container)
            return await self._assemble(container, clock, use)
        except BaseException:
            await container.aclose()
            raise

    async def _store_graphs(self, container: Container) -> LoadReport:
        """Store this world's graphs, then the database-backed load, as every engine process
        does at startup."""
        await self._base.seed.store(container)
        loader = build_graph_loader(
            container, self._base.graphs, extension_hooks=graph_hooks(self._config)
        )
        return await loader.load()

    async def _assemble(self, container: Container, clock: FrozenClock, use: ModelUse) -> World:
        engine_api = create_api_app([create_webhook_router(build_event_intake(container))])
        engine_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=engine_api), base_url=ENGINE_URL
        )
        provider = self._config.provider
        mock = provider.open_mock(clock=clock, engine_url=ENGINE_URL, engine_http=engine_http)
        tracker = TraversalTracker()
        settings = container.settings
        chain = build_model_chain(settings.models)
        budget = ReadingBudget(**settings.models.reading.model_dump())
        reader = ScenarioReader(
            production=TurnReader(
                container.models.agent_runner,
                chain=chain,
                budget=budget,
                clock=clock,
            ),
            choice_check=ScenarioChoiceCheck(
                production=ModelChoiceCheck(
                    container.models.agent_runner, chain=chain, budget=budget, clock=clock
                )
            ),
        )
        faults = VisitFaults()
        start_inputs: list[ScenarioStartInputs] = []

        def with_start_inputs(runtime: GraphRuntime) -> GraphRuntime:
            wrapped = ScenarioStartInputs(runtime, graphs=self._base.graphs, clock=clock)
            start_inputs.append(wrapped)
            return wrapped

        engine = build_conversation_engine(
            container,
            self._base.graphs,
            connectors=[mock.connector],
            owner="simulator",
            outcome_observer=tracker,
            reader=reader,
            choice_check=reader.choice_check,
            # Scenarios script every model reading: placement and value reading
            # place nothing unless a scenario scripts them.
            placer=NoPlacer(),
            value_reader=NoValueReader(),
            # The conversation's lines are the configured ones (no model).
            line_phraser=ConfiguredLines(),
            operation_fault=faults.take,
            wrap_runtime=with_start_inputs,
        )
        return World(
            clock=clock,
            uow_factory=container.uow_factory,
            sweepers=engine.runtime.sweepers,
            tracker=tracker,
            mock=mock.world,
            chat=EngineChat(engine, container.ids),
            graph_under_test=self._config.graph_under_test,
            model_use=use,
            closers=[container.aclose, engine.aclose, mock.aclose, engine_http.aclose],
            contact=Contact("cli", provider.unknown_contact),
            engine=engine,
            reader=reader,
            visit_faults=faults,
            start_inputs=start_inputs[0],
        )


def graph_hooks(config: HarnessConfig) -> list[GraphExtensionHook]:
    """The tenant connector's extension hook plus the config's own."""
    specs = (config.provider.extension_hook, *config.extension_hooks)
    return [load_extension_hook(spec) for spec in specs]


def validated_graphs(graphs_dir: Path, hooks: Sequence[GraphExtensionHook]) -> ImportPlan:
    """Validate every graph under `graphs_dir` for import; raise if any is invalid (a scenario
    run needs all of them)."""
    env = build_graph_validation_env(extension_hooks=hooks)
    plan = plan_import(graphs_dir, env)
    if plan.rejected:
        details = "; ".join(f"{o.location}: {o.detail}" for o in plan.rejected)
        raise ValueError(f"invalid graphs under {graphs_dir}: {details}")
    return plan


def harness_settings(config: HarnessConfig) -> Settings:
    """Engine settings for the harness: explicit database, quiet logs, no busy waits, the
    shared webhook secrets, and one wake at a time (a scenario replays in the same
    order every run, and the memory twin cannot wait on a row lock the way Postgres does).
    `GOOGLE_API_KEY` still comes from the environment or `.env`. Tracing is forced off
    whatever the environment says: a simulated world never sends traces, and never builds or
    closes the Langfuse client a long-lived process shares."""
    events = EventSettings(
        sources_file=str(Path("config/event_sources.yaml").resolve()),
        secrets={name: SecretStr(value) for name, value in config.provider.secrets.items()},
    )
    database = DatabaseSettings(url=config.database_url) if config.database_url else None
    return Settings(
        db=database or DatabaseSettings(),
        tools=ToolSettings(
            extension_hooks=[config.provider.extension_hook, *config.extension_hooks], connectors=[]
        ),
        logging=LoggingSettings(level="WARNING"),
        runtime=RuntimeSettings(busy_wait_s=0.0, wake_concurrency=1),
        events=events,
        tracing=TracingSettings(enabled=False),
    )
