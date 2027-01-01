"""Composition root: the only module that chooses concrete adapters.

Entrypoints (API, worker, CLI) call `build_container(Settings())` once; tests call it with
overrides. Further ports are attributes of `Container` (`runtime`, `tools`, `models`, ...).
"""

import asyncio
import importlib
import os
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import timedelta
from importlib.metadata import entry_points
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

from fastapi import FastAPI

from engine.application.builder.catalog import CatalogService
from engine.application.builder.checks import CheckRunner, CheckService
from engine.application.builder.connections import ConnectionsService
from engine.application.builder.coverage import CoverageService
from engine.application.builder.drafts import DraftService
from engine.application.builder.exporting import GraphExporter
from engine.application.builder.fixtures import FixtureService, FixtureSynthesizer
from engine.application.builder.generation import ScenarioStatusSupport, runnable_event_sources
from engine.application.builder.importing import GraphImporter
from engine.application.builder.lifecycle import GraphLifecycle
from engine.application.builder.loader import SEED_HINT, GraphCatalogLoader, GraphReloader
from engine.application.builder.ports import (
    ConnectedTestWorlds,
    PreviewWorlds,
    ScenarioChecker,
    ScenarioEventSupport,
)
from engine.application.builder.preview_sessions import PreviewLimits, PreviewSessions
from engine.application.builder.preview_targets import PreviewPlanner
from engine.application.builder.previews import PreviewService
from engine.application.builder.publishing import PublishService
from engine.application.builder.suggestions import SuggestionService
from engine.application.builder.teams import load_teams
from engine.application.builder.translation import TranslationService
from engine.application.builder.usage import UsageService
from engine.application.builder.utterances import UtteranceService
from engine.application.builder.validation import CandidateValidator, ValidationService
from engine.application.chat_history import ChatHistory
from engine.application.chat_signals import ChatSignalSender
from engine.application.traversal_export import ExportSchedule, TraversalExporter
from engine.application.traversal_report import TraversalReport, load_traversal_report
from engine.application.web_chat import WebChat
from engine.channels.cli import CLI_CHANNEL
from engine.channels.cli_delivery import CliDelivery
from engine.channels.kafka.aiokafka_broker import (
    create_consumer as create_kafka_consumer,
)
from engine.channels.kafka.aiokafka_broker import (
    create_producer as create_kafka_producer,
)
from engine.channels.kafka.broker import RecordProducer
from engine.channels.kafka.delivery import KafkaContactPhonePublisher, KafkaDelivery
from engine.channels.kafka.intake import KafkaIntake
from engine.channels.port import ChannelDelivery, ContactPhonePublisher
from engine.channels.rendering import PLATFORM_LIMITS, WEB_LIMITS
from engine.channels.web import WebFeedDelivery
from engine.conversation.assembly import ConversationAssembly, ConversationPorts
from engine.conversation.case_status import CaseStatusListener
from engine.conversation.choice_check import ChoiceCheck
from engine.conversation.consent import ConsentCheck
from engine.conversation.customer_context import (
    CustomerContexts,
    CustomerContextSource,
    NoCustomerContext,
)
from engine.conversation.customer_context_operation import OperationCustomerContext
from engine.conversation.greeting import select_greeting_identity
from engine.conversation.guardrails import LiveGuardrails
from engine.conversation.human import HumanThread
from engine.conversation.lines import LinePhraser
from engine.conversation.manager import HandleTurn
from engine.conversation.messages import load_messages
from engine.conversation.notices import ConversationNotices
from engine.conversation.opening import StartConversation
from engine.conversation.placement import Placer
from engine.conversation.reader import Reader, ReadingBudget
from engine.conversation.start_inputs import StartInputs
from engine.conversation.turn_gateway import InboundMessage
from engine.conversation.value_reading import ValueReader
from engine.domain.chat_signals import ChatSignalsHook
from engine.domain.clock import Clock, SystemClock
from engine.domain.contact import ContactChannel
from engine.domain.errors import EngineError
from engine.domain.guardrails import GuardrailRulesSource
from engine.domain.ids import IdGenerator, UuidV7Generator
from engine.domain.traversal import TraversalId
from engine.domain.traversal_export import TraversalExportHook
from engine.domain.traversal_notice import TraversalNoticeHook
from engine.entrypoints.api.app import CorsRule, create_api_app
from engine.entrypoints.api.builder import PREFIX as BUILDER_PREFIX
from engine.entrypoints.api.builder import BuilderServices, create_builder_router
from engine.entrypoints.api.chat import CHAT_POLICY, create_chat_router
from engine.entrypoints.api.chat_history import create_chat_history_router
from engine.entrypoints.api.local_only import (
    CLIENT_HEADER,
    LocalOnlyPolicy,
    ip_literal,
    is_loopback,
    is_private_ip,
)
from engine.entrypoints.api.notices import create_conversation_notice_router
from engine.entrypoints.api.webhooks import create_webhook_router
from engine.entrypoints.chat_commands import ChatSession, ChatSink
from engine.entrypoints.cli import CliDependencies, CommandGroup, create_app
from engine.entrypoints.graph_commands import GraphAdmin
from engine.entrypoints.mock_control import load_mock_scenario
from engine.entrypoints.traversal_commands import ReportLoader
from engine.entrypoints.worker import TickHook, run_worker
from engine.events.correlation import UnmatchedEventDelivery
from engine.events.intake import EventIntake
from engine.events.reconciliation import CorrelationExpirer, InboxReconciler
from engine.events.sources import EventSourceRegistry, load_event_sources
from engine.expr.cel_adapter import CelExpressionEngine
from engine.graph.compiled import GraphRef
from engine.graph.compiler import CompileEnv
from engine.graph.extensions import GraphExtensionHook, GraphExtensions
from engine.graph.jinja_syntax import JinjaTemplateSyntax
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.graph.spec.nodes.agent import AgentSpec
from engine.graph.tools import BUILTIN_PACKAGE, TargetEnvironment
from engine.humans.tasks import HumanTasks
from engine.humans.thread import TaskThread
from engine.models.audit import ModelCallRecorder
from engine.models.audit_store import RepositoryModelCallRecorder
from engine.models.node_scope import VisitModels
from engine.models.port import AgentBudget, AgentRunner, ModelClient
from engine.models.tiers import ModelChain, Tier, TierConfig, TierTable
from engine.models.traced import TracingAgentRunner, TracingModelClient
from engine.nodes import act as act_node
from engine.nodes import agent as agent_node
from engine.nodes import extract as extract_node
from engine.nodes import fetch as fetch_node
from engine.nodes.core import core_executor_registry
from engine.nodes.extraction import DeterministicSlotExtractor
from engine.nodes.model_slot_extraction import ModelAssistedSlotExtractor
from engine.nodes.ports import NodeModels, ScopedToolGateway, SlotExtractor
from engine.nodes.registry import ExecutorRegistry
from engine.observability.logging import configure_logging, get_logger
from engine.observability.tracing import NoOpTracer, Tracer
from engine.persistence.memory.graph_notifier import MemoryGraphChangeNotifier
from engine.persistence.memory.notifier import MemoryWakeupNotifier
from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.database import Database
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.persistence.postgres.db import PostgresDatabase, create_engine
from engine.persistence.postgres.graph_notifier import PostgresGraphChangeNotifier
from engine.persistence.postgres.maintenance import truncate_engine_tables, upgrade_to_head
from engine.persistence.postgres.notifier import PostgresWakeupNotifier
from engine.persistence.postgres.uow import PostgresUnitOfWork
from engine.response.outbox import DeliverySettings, OutboxDelivery, PrepareReplies, ReplyWriter
from engine.response.speaking import (
    ModelReplySpeaker,
    ReplySpeaker,
    SpeakingProfile,
    load_speaking_profile,
)
from engine.response.templates import SandboxTemplateRenderer
from engine.routing.router import Router
from engine.runtime.durable.lease import LeaseKeeper
from engine.runtime.durable.notices import NoticeDelivery, NoticeListener, NoticeSender
from engine.runtime.durable.runtime import DurableGraphRuntime, RuntimeConfig
from engine.runtime.durable.sweepers import Sweepers, SweepReport
from engine.runtime.durable.wake_loop import WakeLoop, WakeSettings
from engine.runtime.graphs import GraphRefresher
from engine.runtime.port import (
    ConversationContext,
    GraphRuntime,
    MessagePhraser,
    MessagesEvent,
    NoOutcomeListener,
    OutcomeEvent,
    OutcomeListener,
)
from engine.runtime.services import ModelScopeFactory, NodeServices, ToolScopeFactory, VisitScope
from engine.runtime.walker import Walker, WalkerSettings
from engine.settings import (
    PUBLISHED_SECRET_PREFIX,
    ConversationSettings,
    ModelSettings,
    ModelTierSettings,
    Settings,
    TracingSettings,
)
from engine.tools.act_protocol import ActProtocol
from engine.tools.catalog import ConnectorDeps, build_connectors
from engine.tools.correlation import CorrelationRegisteredListener, CorrelationRegistrar
from engine.tools.evidence_store import ToolCallEvidenceSink
from engine.tools.gateway import OperationFault, ToolGateway
from engine.tools.prefetch import PrefetchSnapshots
from engine.tools.redaction import PiiRedactor
from engine.tools.results import CallScope, EvidenceSink
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import Connector, InboundSessionBinding
from engine.tools.traced import TracingToolGateway
from engine.tools.turn_memo import TurnMemo

log = get_logger(__name__)

type PersistenceBackend = Literal["postgres", "memory"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Container:
    """The wired ports. Immutable once built; close it with `aclose()`."""

    settings: Settings
    clock: Clock
    ids: IdGenerator
    db: Database
    uow_factory: UnitOfWorkFactory
    models: "ModelGateway"
    notifier: WakeupNotifier
    graph_notifier: GraphChangeNotifier
    """Announces stored-graph changes to every process."""
    tracer: Tracer = field(default_factory=NoOpTracer)
    """Spans for turns, wakes, visits, and model calls; a no-op unless tracing is on."""

    async def aclose(self) -> None:
        """Release resources held by adapters (connection pools, model HTTP clients, pending
        spans). Every step runs even when an earlier one fails, so pending spans are still
        flushed and the pool still closes; the first failure is raised at the end."""
        steps: tuple[tuple[str, Callable[[], Awaitable[None]]], ...] = (
            ("graph_notifier", self.graph_notifier.close),
            ("notifier", self.notifier.close),
            ("models", self.models.aclose),
            ("tracer", self.tracer.aclose),
            ("db", self.db.close),
        )
        first: Exception | None = None
        for name, close in steps:
            try:
                await close()
            except Exception as error:
                log.warning("container.close_failed", step=name, exc_info=True)
                first = first or error
        if first is not None:
            raise first


def build_container(
    settings: Settings,
    *,
    clock: Clock | None = None,
    ids: IdGenerator | None = None,
    persistence: PersistenceBackend = "postgres",
    configure_logs: bool = True,
    model_recorder: ModelCallRecorder | None = None,
    memory_store: MemoryStore | None = None,
) -> Container:
    """Wire every core port from `settings`.

    Overrides: `clock` and `ids` replace the system clock and UUIDv7 generator (tests pass a
    `FrozenClock` and a seeded generator); `persistence="memory"` swaps Postgres for the
    in-memory twins. No connection is opened here; the pool connects on first use.
    `model_recorder` receives model-call audit records (default: `model_call` rows through
    the container's units of work, each record in its own).
    `memory_store` lets several memory containers share one store (like several workers
    sharing one database, in tests).
    Model adapters are built lazily: the container builds without `GOOGLE_API_KEY`.
    """
    if configure_logs:
        configure_logging(settings.logging)
    resolved_clock = clock if clock is not None else SystemClock()
    resolved_ids = ids if ids is not None else UuidV7Generator(resolved_clock)
    db, uow_factory, notifier, graph_notifier = _build_persistence(
        settings, persistence, memory_store
    )
    tracer = build_tracer(settings.tracing, tenant_id=settings.runtime.tenant_id, verify=True)
    return Container(
        tracer=tracer,
        settings=settings,
        clock=resolved_clock,
        ids=resolved_ids,
        db=db,
        uow_factory=uow_factory,
        models=ModelGateway(
            settings.models,
            tracer=tracer,
            clock=resolved_clock,
            recorder=model_recorder
            if model_recorder is not None
            else RepositoryModelCallRecorder(
                uow_factory=uow_factory, ids=resolved_ids, clock=resolved_clock
            ),
        ),
        notifier=notifier,
        graph_notifier=graph_notifier,
    )


def build_tracer(
    settings: TracingSettings, *, tenant_id: str | None = None, verify: bool = False
) -> Tracer:
    """The Langfuse tracer when tracing is on and both keys are set, else a no-op. Never
    raises: a client that cannot be built leaves tracing off. `verify` starts the
    background connection check (once per process; it only logs)."""
    if not settings.enabled:
        return NoOpTracer()
    if not settings.active:
        log.warning("tracing.disabled", reason="RE_TRACING__PUBLIC_KEY / SECRET_KEY not set")
        return NoOpTracer()
    from engine.observability.langfuse_tracer import (
        LangfuseConfig,
        LangfuseTracer,
        build_langfuse_client,
    )

    assert settings.public_key is not None
    assert settings.secret_key is not None
    if settings.mask_identifiers and not settings.user_hash_salt.get_secret_value():
        log.warning(
            "tracing.user_hash_unsalted",
            reason="RE_TRACING__MASK_IDENTIFIERS is on but RE_TRACING__USER_HASH_SALT is empty: "
            "the hashed user id can be reversed by trying every phone number; set a secret salt",
        )
    config = LangfuseConfig(
        public_key=settings.public_key.get_secret_value(),
        secret_key=settings.secret_key.get_secret_value(),
        host=settings.host,
        sample_rate=settings.sample_rate,
        capture_content=settings.capture_content,
        mask_identifiers=settings.mask_identifiers,
        user_hash_salt=settings.user_hash_salt.get_secret_value(),
        environment=settings.environment,
        release=settings.release,
        tenant_id=tenant_id,
    )
    try:
        tracer = LangfuseTracer(build_langfuse_client(config), config)
    except Exception:
        log.warning("tracing.disabled", reason="client init failed", exc_info=True)
        return NoOpTracer()
    log.info(
        "tracing.enabled",
        host=config.host,
        environment=config.environment,
        release=config.release,
        sample_rate=config.sample_rate,
        capture_content=config.capture_content,
        mask_identifiers=config.mask_identifiers,
    )
    if verify:
        tracer.verify_in_background()
    return tracer


def _build_persistence(
    settings: Settings, backend: PersistenceBackend, memory_store: MemoryStore | None = None
) -> tuple[Database, UnitOfWorkFactory, WakeupNotifier, GraphChangeNotifier]:
    if backend == "memory":
        store = memory_store if memory_store is not None else MemoryStore()

        def memory_uow() -> UnitOfWork:
            return MemoryUnitOfWork(store)

        return store, memory_uow, MemoryWakeupNotifier(), MemoryGraphChangeNotifier()

    database = PostgresDatabase(create_engine(settings.db))

    def postgres_uow() -> UnitOfWork:
        return PostgresUnitOfWork(database.engine)

    notifier = PostgresWakeupNotifier(database.engine, database_url=settings.db.url)
    graph_notifier = PostgresGraphChangeNotifier(database.engine, database_url=settings.db.url)
    return database, postgres_uow, notifier, graph_notifier


# --- model gateway ------------------------------------------------------------------


class ModelGateway:
    """Lazily built model adapters.

    The Gemini/ADK adapters are imported and constructed on first access, so containers that
    never call a model don't pay the import cost, and a missing `GOOGLE_API_KEY` only fails
    when a model is actually called (`ModelNotConfigured`).
    """

    def __init__(
        self,
        settings: ModelSettings,
        *,
        clock: Clock,
        recorder: ModelCallRecorder,
        tracer: Tracer | None = None,
    ):
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        # Off, the adapters are used as they are: no decorator on the model path.
        self._traced = not isinstance(self._tracer, NoOpTracer)
        self._settings = settings
        self._clock = clock
        self._recorder = recorder
        self.tiers: TierTable = build_tier_table(settings)
        self._client: ModelClient | None = None
        self._raw_client: ModelClient
        self._agent_runner: AgentRunner | None = None
        self._closers: list[Callable[[], Awaitable[None]]] = []

    async def aclose(self) -> None:
        """Close the adapters' HTTP clients (only those that were built)."""
        for close in reversed(self._closers):
            await close()
        self._closers.clear()

    @property
    def recorder(self) -> ModelCallRecorder:
        """Where the adapters send model-call audit records."""
        return self._recorder

    @property
    def client(self) -> ModelClient:
        if self._client is None:
            from engine.models.genai_client import GenAIModelClient

            client = GenAIModelClient(
                api_key=self._settings.google_api_key,
                tiers=self.tiers,
                recorder=self._recorder,
                clock=self._clock,
            )
            self._closers.append(client.aclose)
            self._raw_client = client
            self._client = TracingModelClient(client, self._tracer) if self._traced else client
        return self._client

    def _unwrapped_client(self) -> ModelClient:
        """The agent runner's fallback client: its structured call is part of the run's
        generation span, so it is not traced twice."""
        _ = self.client
        return self._raw_client

    @property
    def agent_node_budget(self) -> AgentBudget:
        """The ceiling of one `AGENT` node visit (`models.agent_node`)."""
        limits = self._settings.agent_node
        return AgentBudget(
            max_tool_calls=limits.max_tool_calls,
            max_model_calls=limits.max_model_calls,
            timeout_s=limits.timeout_s,
        )

    @property
    def agent_runner(self) -> AgentRunner:
        if self._agent_runner is None:
            from engine.models.adk_agent_runner import AdkAgentRunner

            runner = AdkAgentRunner(
                api_key=self._settings.google_api_key,
                tiers=self.tiers,
                fallback=self._unwrapped_client(),
                recorder=self._recorder,
                clock=self._clock,
            )
            self._closers.append(runner.aclose)
            self._agent_runner = (
                TracingAgentRunner(runner, self._tracer) if self._traced else runner
            )
        return self._agent_runner


MODEL_NODE_MODULES = (extract_node, agent_node)
"""Node modules whose executors call models (importing them registers `EXTRACT` and `AGENT`)."""


def node_model_scope(container: Container) -> ModelScopeFactory:
    """The runtime's per-visit model access (`build_runtime(model_scope=...)`): calls go
    through `container.models` and are audited against the visit."""
    tenant_id = container.settings.runtime.tenant_id
    gateway = container.models

    def scope(visit: VisitScope) -> NodeModels:
        return VisitModels(
            client=gateway.client,
            agents=lambda: gateway.agent_runner,
            agent_budget=gateway.agent_node_budget,
            tiers=gateway.tiers,
            tenant_id=tenant_id,
            traversal_id=visit.traversal_id,
            visit_seq=visit.visit_seq,
        )

    return scope


def model_slot_extractor() -> SlotExtractor:
    """`COLLECT` slot extraction with the model step (`build_runtime(extractor=...)`)."""
    return ModelAssistedSlotExtractor()


def build_tier_table(settings: ModelSettings) -> TierTable:
    """Settings → the tier table the adapters use."""
    configured: dict[Tier, ModelTierSettings] = {
        Tier.UNDERSTANDING: settings.understanding,
        Tier.BINDING: settings.binding,
        Tier.VISION: settings.vision,
        Tier.REASONING: settings.reasoning,
        Tier.SPEAKING: settings.speaking,
    }
    return {
        tier: TierConfig(
            tier=tier,
            model_id=values.model_id,
            thinking_level=values.thinking_level,
            temperature=values.temperature,
            max_output_tokens=values.max_output_tokens,
            timeout_s=values.timeout_s,
            safety_threshold=values.safety_threshold,
        )
        for tier, values in configured.items()
    }


def build_second_reading(settings: ModelSettings) -> tuple[ModelChain, ReadingBudget]:
    """The deeper reading: the binding model alone, at `models.second_reading`'s
    thinking level, output cap and budget."""
    deeper = settings.second_reading
    primary = replace(
        build_tier_table(settings)[Tier.BINDING],
        thinking_level=deeper.thinking_level,
        max_output_tokens=deeper.max_output_tokens,
    )
    budget = ReadingBudget(
        timeout_s=deeper.timeout_s,
        primary_attempt_s=deeper.primary_attempt_s,
        min_attempt_s=deeper.min_attempt_s,
        max_model_calls=deeper.max_model_calls,
    )
    return (primary,), budget


def build_model_chain(settings: ModelSettings) -> ModelChain:
    """The reading's model chain: `models.binding`, then each of
    `models.binding_fallbacks` in order, inheriting the binding tier's other fields. With no
    fallbacks set, the binding model once more."""
    primary = build_tier_table(settings)[Tier.BINDING]
    if settings.binding_fallbacks is None:
        return (primary, primary)
    fallbacks = tuple(
        replace(primary, model_id=f.model_id, thinking_level=f.thinking_level)
        for f in settings.binding_fallbacks
    )
    return (primary, *fallbacks)


# --- graph validation and the CLI -----------------------------------------------------


def build_graph_validation_env(
    *,
    target: TargetEnvironment = TargetEnvironment.LOCAL,
    extension_hooks: Sequence[GraphExtensionHook] = (),
) -> ValidationEnv:
    """Wire the validator: CEL, Jinja syntax, and the registries extension hooks fill.

    Connector packages provide the hooks; until then the registries hold only the
    engine's built-in types and functions.
    """
    extensions = graph_extensions(extension_hooks)
    return ValidationEnv(
        expressions=CelExpressionEngine(extensions.functions),
        templates=JinjaTemplateSyntax(),
        types=extensions.types,
        tools=extensions.tools,
        target=target,
        vocabulary=extensions.vocabulary,
    )


def load_extension_hook(spec: str) -> GraphExtensionHook:
    """Import a hook named `package.module:function`."""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise ValueError(f"extension hook {spec!r} must look like 'package.module:function'")
    hook = getattr(importlib.import_module(module_name), attribute)
    if not callable(hook):
        raise TypeError(f"extension hook {spec!r} is not callable")
    return cast(GraphExtensionHook, hook)


def configured_extension_hooks(
    settings: Settings, extra: Sequence[str] = ()
) -> list[GraphExtensionHook]:
    """The hooks named in `settings.tools.extension_hooks` plus `extra` (CLI `-x`), each once."""
    specs = list(dict.fromkeys([*settings.tools.extension_hooks, *extra]))
    return [load_extension_hook(spec) for spec in specs]


def cli_dependencies() -> CliDependencies:
    def graph_env(target: TargetEnvironment, hooks: Sequence[str]) -> ValidationEnv:
        return build_graph_validation_env(
            target=target, extension_hooks=configured_extension_hooks(Settings(), hooks)
        )

    return CliDependencies(
        graph_env=graph_env,
        graphs=graph_admin,
        graph_target=lambda: TargetEnvironment(Settings().tools.target),
        chat=chat_session,
        traversal=traversal_report_loader(),
        worker=run_engine_worker,
        kafka=run_kafka_channel,
        tasks=human_task_services,
    )


def run_cli() -> None:
    """Console script `rengine` (wired here because only bootstrap picks implementations)."""
    create_app(cli_dependencies(), plugins=discover_cli_plugins())()


CLI_PLUGIN_GROUP = "rengine.commands"


def discover_cli_plugins() -> list[CommandGroup]:
    """Command groups other workspace packages publish under the `rengine.commands` entry
    point group (e.g. the simulator's `sim`). The engine never imports those packages
    (import contract `engine-generic`); each entry point names a zero-argument factory
    returning a `CommandGroup`."""
    groups: list[CommandGroup] = []
    for entry in sorted(entry_points(group=CLI_PLUGIN_GROUP), key=lambda e: e.name):
        try:
            group = entry.load()()
        except Exception as error:  # a broken plugin must not take the other commands down
            print(f"rengine: skipping command group {entry.name!r}: {error}", file=sys.stderr)
            continue
        if not isinstance(group, CommandGroup):
            print(f"rengine: entry point {entry.value!r} is not a CommandGroup", file=sys.stderr)
            continue
        groups.append(group)
    return groups


# --- throwaway databases (simulator, dev tooling) --------------------------------------------


def migrate_database(database_url: str) -> None:
    """Apply every migration to `database_url` (synchronous; call before building a container)."""
    upgrade_to_head(database_url)


async def reset_database(container: Container) -> None:
    """Delete every row of every engine table: for throwaway databases only (the simulator's
    fresh state per scenario). A memory container is reset by building a new one."""
    if not isinstance(container.db, PostgresDatabase):
        raise TypeError("reset_database needs a Postgres container; build a new memory one")
    await truncate_engine_tables(container.db.engine)


# --- tool gateway -----------------------------------------------------------------------


def build_tool_gateway(
    settings: Settings,
    *,
    clock: Clock,
    connectors: Sequence[Connector] | None = None,
    evidence: EvidenceSink | None = None,
    operation_fault: OperationFault | None = None,
    snapshots: PrefetchSnapshots | None = None,
) -> ToolGateway:
    """The gateway over `connectors`, or over those `settings.tools.connectors` names.

    `evidence` receives every call's evidence (the `tool_call` row; default: discard).
    Close the connectors (their HTTP clients) when done."""
    resolved = (
        list(connectors)
        if connectors is not None
        else build_connectors(settings.tools.connectors, ConnectorDeps(clock=clock))
    )
    return ToolGateway(
        resolved,
        clock=clock,
        target=TargetEnvironment(settings.tools.target),
        evidence=evidence,
        operation_fault=operation_fault,
        snapshots=snapshots,
        turn_memo=TurnMemo() if settings.tools.turn_reuse else None,
    )


BUILTIN_CONNECTOR_FACTORY = "connectors_builtin.connector:from_deps"
"""The engine-hosted tools (`engine.counter.*`, `engine.contact.*`); always in the gateway."""
TOOL_NODE_MODULES = (act_node, fetch_node)
"""Importing them registers the `FETCH` and `ACT` executors."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolBundle:
    """The gateway with persistence behind it: evidence rows, the ACT protocol, correlations.
    Pass `scope` to `build_runtime(tool_scope=...)`; `aclose()` closes every connector."""

    gateway: ToolGateway
    connectors: tuple[Connector, ...]
    act: ActProtocol
    correlations: CorrelationRegistrar
    scope: ToolScopeFactory

    async def aclose(self) -> None:
        for connector in self.connectors:
            await connector.aclose()


def build_tools(
    container: Container,
    *,
    connectors: Sequence[Connector] | None = None,
    correlation_listener: CorrelationRegisteredListener | None = None,
    operation_fault: OperationFault | None = None,
    contact_phone: ContactPhonePublisher | None = None,
) -> ToolBundle:
    """Wire the tool gateway for the runtime: `connectors` (default: the configured
    factories) plus the built-in connector, PII redaction from their models, `tool_call`
    evidence, the ACT protocol, and correlation registration (default listener: the
    early-event delivery from `build_unmatched_delivery`)."""
    settings = container.settings
    tenant_id = settings.runtime.tenant_id
    deps = ConnectorDeps(
        clock=container.clock,
        uow_factory=container.uow_factory,
        tenant_id=tenant_id,
        contact_phone=contact_phone,
    )
    resolved = (
        list(connectors)
        if connectors is not None
        else build_connectors(settings.tools.connectors, deps)
    )
    if not any(connector.package == BUILTIN_PACKAGE for connector in resolved):
        resolved = [*build_connectors([BUILTIN_CONNECTOR_FACTORY], deps), *resolved]
    redactor = PiiRedactor.for_operations(
        spec for connector in resolved for spec in connector.operation_specs()
    )
    sink = ToolCallEvidenceSink(
        container.uow_factory, ids=container.ids, tenant_id=tenant_id, redactor=redactor
    )
    gateway = build_tool_gateway(
        settings,
        clock=container.clock,
        connectors=resolved,
        evidence=sink,
        operation_fault=operation_fault,
        snapshots=PrefetchSnapshots(container.uow_factory),
    )
    act = ActProtocol(
        gateway,
        container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        tenant_id=tenant_id,
        redactor=redactor,
        in_flight_margin=timedelta(seconds=settings.tools.write_in_flight_margin_s),
    )
    correlations = CorrelationRegistrar(
        container.uow_factory,
        clock=container.clock,
        tenant_id=tenant_id,
        ttl=timedelta(seconds=settings.tools.correlation_ttl_s),
        # Early events held unmatched are delivered the moment the correlation exists.
        listener=correlation_listener or build_unmatched_delivery(container),
    )

    def scope(visit: VisitScope) -> ScopedToolGateway:
        scoped = ScopedTools(
            gateway,
            tools=frozenset(use.tool for use in visit.node.spec.tool_uses()),
            scope=CallScope(
                traversal_id=visit.traversal_id,
                case_id=visit.case_id,
                turn_id=visit.turn_id,
                node_id=visit.node.id,
                visit_seq=visit.visit_seq,
                conversation_id=visit.conversation_id,
                contact=visit.contact,
                caller_address=visit.caller_address,
                turn_session_id=visit.turn_session_id,
                allow_prefetch_data=visit.allow_prefetch_data,
            ),
            ids=container.ids,
            prefetch_max_ages=visit.prefetch_max_ages,
            act=act,
            correlations=correlations,
        )
        # An agent's calls get their span from the agent runner (`TracingAgentToolset`).
        traced = not isinstance(container.tracer, NoOpTracer) and not isinstance(
            visit.node.spec, AgentSpec
        )
        return TracingToolGateway(scoped, container.tracer) if traced else scoped

    return ToolBundle(
        gateway=gateway,
        connectors=tuple(resolved),
        act=act,
        correlations=correlations,
        scope=scope,
    )


# --- graph runtime ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeBundle:
    """The durable runtime and the worker duties that drive it."""

    runtime: DurableGraphRuntime
    sweepers: Sweepers
    graphs: GraphRegistry


# --- stored graphs --------------------------------------------------------------


def build_graph_loader(
    container: Container,
    registry: GraphRegistry,
    *,
    extension_hooks: Sequence[GraphExtensionHook] | None = None,
) -> GraphCatalogLoader:
    """The loader that fills `registry` from the container's database. Stored graphs compile
    with the configured extension hooks (connector types, tools, functions) unless
    `extension_hooks` names others."""
    settings = container.settings
    hooks = configured_extension_hooks(settings) if extension_hooks is None else extension_hooks
    return GraphCatalogLoader(
        uow_factory=container.uow_factory,
        registry=registry,
        env=build_graph_validation_env(
            target=TargetEnvironment(settings.tools.target), extension_hooks=hooks
        ),
        tenant_id=settings.runtime.tenant_id,
    )


class SpecialGraphsMissing(EngineError):
    """A graph the conversation layer starts by its pinned ref (the emergency or handoff graph
    in settings) is not stored, or did not load, so the first safety-preempted or handoff turn
    would fail."""


def special_graph_refs(settings: Settings) -> tuple[GraphRef, ...]:
    """The configured graph versions the conversation layer starts by pinned reference."""
    names = (
        settings.conversation.emergency_graph,
        settings.conversation.handoff_graph,
        settings.conversation.voice_handoff_graph,
    )
    refs = (GraphRef.parse(name) for name in names if name is not None)
    return tuple(ref for ref in refs if ref is not None)


def require_special_graphs(settings: Settings, registry: GraphRegistry) -> None:
    """Raise `SpecialGraphsMissing` unless every special graph is loaded in `registry`."""
    missing = [str(ref) for ref in special_graph_refs(settings) if ref not in registry]
    if missing:
        raise SpecialGraphsMissing(
            f"the special graphs {missing} (RE_CONVERSATION__EMERGENCY_GRAPH / "
            "HANDOFF_GRAPH / VOICE_HANDOFF_GRAPH) are not loaded from the database, so "
            f"safety-preempted and handoff turns would fail. Seed the database: {SEED_HINT}"
        )


def _log_reloader_end(task: "asyncio.Task[None]") -> None:
    if not task.cancelled() and task.exception() is not None:
        error = task.exception()
        log.error("graph.reloader.died", error=type(error).__name__, detail=str(error))


@asynccontextmanager
async def keep_graphs_loaded(
    container: Container,
    registry: GraphRegistry,
    *,
    extension_hooks: Sequence[GraphExtensionHook] | None = None,
    loader: GraphCatalogLoader | None = None,
    require_special: bool = False,
) -> AsyncIterator[GraphCatalogLoader]:
    """Load every stored graph into `registry`, then keep it fresh in the background: reload
    on each graph-change notification and every `builder.reload_poll_s`. The background task
    is cancelled on exit. Processes read graphs from the database only.

    Listening starts before the first load, so a change committed in between is not left for
    the next poll. `loader` is the one the runtime reads through (`build_graph_loader`, built
    first so the conversation engine can be given it). With `require_special`, startup fails
    with `SpecialGraphsMissing` unless the emergency and handoff graphs loaded (the chat and
    API processes, which take turns; the worker may start without them)."""
    loader = loader or build_graph_loader(container, registry, extension_hooks=extension_hooks)
    await container.graph_notifier.listen()
    await loader.load()
    if require_special:
        require_special_graphs(container.settings, registry)
    reloader = GraphReloader(
        loader,
        container.graph_notifier,
        poll_interval_s=container.settings.builder.reload_poll_s,
    )
    task = asyncio.create_task(reloader.run(), name="graph-reloader")
    task.add_done_callback(_log_reloader_end)
    try:
        yield loader
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def build_graph_importer(container: Container) -> GraphImporter:
    return GraphImporter(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        notifier=container.graph_notifier,
        tenant_id=container.settings.runtime.tenant_id,
    )


def build_graph_admin(container: Container) -> GraphAdmin:
    """Import, export, and the version lifecycle on the container's database."""
    tenant_id = container.settings.runtime.tenant_id
    return GraphAdmin(
        importer=build_graph_importer(container),
        exporter=GraphExporter(uow_factory=container.uow_factory, tenant_id=tenant_id),
        lifecycle=GraphLifecycle(
            uow_factory=container.uow_factory,
            clock=container.clock,
            ids=container.ids,
            notifier=container.graph_notifier,
            tenant_id=tenant_id,
            pinned=special_graph_refs(container.settings),
        ),
    )


def load_scenario_checker(settings: Settings) -> ScenarioChecker | None:
    """The publish gate's checker from `builder.scenario_checker` (`module:function`, a
    factory called with the settings); None when unset (check requests are then
    refused). The engine never imports the simulator: it is named only in settings."""
    spec = settings.builder.scenario_checker
    if not spec:
        return None
    return cast(ScenarioChecker, _load_factory(spec, "scenario checker")(settings))


def load_preview_worlds(settings: Settings) -> PreviewWorlds | None:
    """The preview-world adapter from `builder.preview_worlds` (`module:function`, a factory
    called with the settings); None when unset (previews are then refused). Like
    the checker, it is named only in settings, so the engine never imports the simulator."""
    spec = settings.builder.preview_worlds
    if not spec:
        return None
    return cast(PreviewWorlds, _load_factory(spec, "preview worlds")(settings))


def load_connected_test_worlds(settings: Settings) -> ConnectedTestWorlds | None:
    """A separate, explicit backend-test adapter; never used by ordinary previews/checks."""
    spec = settings.builder.connected_test_worlds
    if not spec:
        return None
    return cast(ConnectedTestWorlds, _load_factory(spec, "connected test worlds")(settings))


def load_fixture_synthesizer(settings: Settings) -> FixtureSynthesizer | None:
    spec = settings.builder.fixture_synthesizer
    if not spec:
        return None
    return cast(FixtureSynthesizer, _load_factory(spec, "fixture synthesizer")(settings))


def _load_factory(spec: str, what: str) -> Callable[[Settings], object]:
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise ValueError(f"{what} {spec!r} must look like 'package.module:function'")
    factory = getattr(importlib.import_module(module_name), attribute)
    if not callable(factory):
        raise TypeError(f"{what} {spec!r} is not callable")
    return cast(Callable[[Settings], object], factory)


def build_check_service(
    container: Container,
    checker: ScenarioChecker | None,
    *,
    validator: CandidateValidator | None = None,
) -> CheckService:
    """`validator` makes a check request refuse a draft that does not validate (the builder
    API passes its own); without one only the scenarios are judged."""
    return CheckService(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        checker=checker,
        tenant_id=container.settings.runtime.tenant_id,
        validator=validator,
    )


def build_check_runner(
    container: Container, checker: ScenarioChecker, *, owner: str | None = None
) -> CheckRunner:
    settings = container.settings
    pinned = list(special_graph_refs(settings))
    env = build_graph_validation_env(
        target=TargetEnvironment(settings.tools.target),
        extension_hooks=configured_extension_hooks(settings),
    )
    return CheckRunner(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        checker=checker,
        owner=owner or _check_owner(settings.runtime.worker_id, container.ids),
        lease=timedelta(seconds=settings.builder.check_lease_s),
        max_attempts=settings.builder.check_max_attempts,
        pinned=pinned,
        coverage=CoverageService(
            container.uow_factory,
            settings.runtime.tenant_id,
            CompileEnv(env.expressions, env.templates),
        ),
    )


def _check_owner(worker_id: str | None, ids: IdGenerator) -> str:
    """Unique per process even when `RE_RUNTIME__WORKER_ID` is shared (the worker and
    `rengine chat` both run checks): check leases fence on the owner alone."""
    if worker_id is None:
        return _worker_name(ids)
    return f"{worker_id}:{ids.new().hex[-8:]}"


def _log_runner_end(task: "asyncio.Task[None]") -> None:
    if not task.cancelled() and task.exception() is not None:
        error = task.exception()
        log.error("check.worker.died", error=type(error).__name__, detail=str(error))


@asynccontextmanager
async def keep_checks_running(container: Container) -> AsyncIterator[CheckRunner | None]:
    """Run queued scenario checks in the background, polling every
    `builder.check_poll_s`, while the context is open. Without a configured checker nothing
    runs (None). Exiting cancels a check in progress; its run is reclaimed once its lease
    expires."""
    checker = load_scenario_checker(container.settings)
    if checker is None:
        yield None
        return
    runner = build_check_runner(container, checker)
    stop = asyncio.Event()
    task = asyncio.create_task(
        runner.run(poll_interval_s=container.settings.builder.check_poll_s, stop=stop),
        name="check-runner",
    )
    task.add_done_callback(_log_runner_end)
    try:
        yield runner
    finally:
        stop.set()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@asynccontextmanager
async def graph_admin() -> AsyncIterator[GraphAdmin]:
    """`rengine graph import|export|list|activate|retire` on the dev Postgres."""
    container = build_container(Settings())
    try:
        yield build_graph_admin(container)
    finally:
        await container.aclose()


def build_runtime(
    container: Container,
    graphs: GraphRegistry,
    *,
    listener: OutcomeListener | None = None,
    executors: ExecutorRegistry | None = None,
    extractor: SlotExtractor | None = None,
    tool_scope: ToolScopeFactory | None = None,
    model_scope: ModelScopeFactory | None = None,
    extension_hooks: Sequence[GraphExtensionHook] = (),
    owner: str | None = None,
    conversation_context: ConversationContext | None = None,
    graph_refresher: GraphRefresher | None = None,
    message_phraser: MessagePhraser | None = None,
    traversal_notice: TraversalNoticeHook | None = None,
) -> RuntimeBundle:
    """Wire `DurableGraphRuntime` from the container: repositories, notifier, clock, ids.

    Callers pass the other pieces: `tool_scope`, `model_scope=node_model_scope(container)`
    and `extractor=model_slot_extractor()` (without them `EXTRACT` and `AGENT` follow `error`
    and `COLLECT` extraction stays deterministic), executors for their node types via `executors`,
    and a `listener` that enqueues outbox messages. `graph_refresher` (the process's
    `GraphCatalogLoader`) lets a wake or start read a version this process has not reloaded yet
    from the database. With `traversal_notice` (a connector's hook) every ending and
    handoff is written as a notice in its unit of work and sent by the worker."""
    settings = container.settings.runtime
    worker = owner or settings.worker_id or _worker_name(container.ids)
    extensions = GraphExtensions()
    for hook in extension_hooks:
        hook(extensions)
    services = NodeServices(
        expressions=CelExpressionEngine(extensions.functions),
        renderer=SandboxTemplateRenderer(),
        extractor=extractor or DeterministicSlotExtractor(),
        tool_scope=tool_scope,
        model_scope=model_scope,
    )
    walker = Walker(
        graphs=graphs,
        executors=executors or core_executor_registry(),
        services=services,
        clock=container.clock,
        ids=container.ids,
        settings=WalkerSettings(
            default_prompt_ttl=timedelta(seconds=settings.default_prompt_ttl_s)
        ),
        tracer=container.tracer,
    )
    lease_ttl = timedelta(seconds=settings.lease_ttl_s)
    resolved_listener: OutcomeListener = listener or NoOutcomeListener()
    if traversal_notice is not None:
        resolved_listener = NoticeListener(
            resolved_listener,
            conversation=conversation_context,
            clock=container.clock,
            ids=container.ids,
        )
    keeper = LeaseKeeper(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ttl=lease_ttl,
        extend_after=timedelta(seconds=settings.lease_extend_after_s),
    )
    loop = WakeLoop(
        uow_factory=container.uow_factory,
        walker=walker,
        keeper=keeper,
        listener=resolved_listener,
        clock=container.clock,
        settings=WakeSettings(
            lease_ttl=lease_ttl,
            visit_budget=settings.visit_budget,
            wake_failed_message=settings.wake_failed_message,
            phrasing_timeout=timedelta(seconds=settings.phrasing_timeout_s),
        ),
        conversation=conversation_context,
        refresher=graph_refresher,
        phraser=message_phraser,
    )
    runtime = DurableGraphRuntime(
        uow_factory=container.uow_factory,
        graphs=graphs,
        walker=walker,
        loop=loop,
        notifier=container.notifier,
        listener=resolved_listener,
        clock=container.clock,
        ids=container.ids,
        config=RuntimeConfig(
            tenant_id=settings.tenant_id,
            owner=worker,
            lease_ttl=lease_ttl,
            busy_wait=timedelta(seconds=settings.busy_wait_s),
            max_wake_failures=settings.max_wake_failures,
        ),
        refresher=graph_refresher,
        tracer=container.tracer,
    )
    sweepers = Sweepers(
        runtime=runtime,
        uow_factory=container.uow_factory,
        notifier=container.notifier,
        clock=container.clock,
        ids=container.ids,
        tenant_id=settings.tenant_id,
        batch_size=settings.batch_size,
        wake_concurrency=settings.wake_concurrency,
        notices=None
        if traversal_notice is None
        else NoticeSender(
            traversal_notice,
            uow_factory=container.uow_factory,
            clock=container.clock,
            delivery=NoticeDelivery(
                timeout=timedelta(seconds=settings.traversal_notice_timeout_s),
                retry_after=timedelta(seconds=settings.traversal_notice_retry_s),
                retry_cap=timedelta(seconds=settings.traversal_notice_retry_cap_s),
                max_attempts=settings.traversal_notice_max_attempts,
                batch_size=settings.batch_size,
            ),
        ),
    )
    return RuntimeBundle(runtime=runtime, sweepers=sweepers, graphs=graphs)


WAKE_POOL_HEADROOM = 2
"""Pooled connections a worker keeps for duties other than wakes (notify, graph reload
polls, scenario-check claims, the inbox reconciler) when sizing `wake_concurrency`."""
CONNECTIONS_PER_WAKE = 2
"""Pooled connections one wake can hold at once: a checkpoint's unit of work stays open
across the outcome's phrasing call, whose audit row takes a second one (and a node's own unit
of work can overlap the lease keeper's)."""


def warn_if_wakes_exceed_pool(settings: Settings) -> bool:
    """Log `worker.wake_concurrency_exceeds_pool` (and return True) when the worker's wakes
    could hold more pooled connections than the pool leaves for them: wakes past
    that wait for a connection (up to `db.pool_timeout_s`) instead of running."""
    pool = settings.db.pool_size + settings.db.max_overflow
    needed = CONNECTIONS_PER_WAKE * settings.runtime.wake_concurrency + WAKE_POOL_HEADROOM
    if needed <= pool:
        return False
    log.warning(
        "worker.wake_concurrency_exceeds_pool",
        wake_concurrency=settings.runtime.wake_concurrency,
        connections_needed=needed,
        pool_size=settings.db.pool_size,
        max_overflow=settings.db.max_overflow,
        headroom=WAKE_POOL_HEADROOM,
        hint="lower RE_RUNTIME__WAKE_CONCURRENCY or raise RE_DB__POOL_SIZE / RE_DB__MAX_OVERFLOW",
    )
    return True


def _worker_name(ids: IdGenerator) -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{ids.new().hex[-8:]}"


# --- conversation layer ---------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationEngine:
    """The orchestrator wired end to end: runtime, tools, and the conversation use cases.

    `handle_turn(InboundMessage) -> TurnReply` handles one inbound message;
    `start_conversation(channel=, user_key=, new=)` opens a conversation (continuity offer or
    greeting); replies land in the outbox (deliver them with `build_outbox_delivery`)."""

    runtime: RuntimeBundle
    tools: ToolBundle
    handle_turn: HandleTurn
    start_conversation: StartConversation
    router: Router
    customer_contexts: CustomerContexts
    guardrails: LiveGuardrails
    kafka_producer: RecordProducer | None = None
    """The Kafka producer of a process run with `RE_KAFKA__ENABLED` (closed with the engine)."""

    async def aclose(self) -> None:
        await self.customer_contexts.aclose()
        await self.tools.aclose()
        if self.kafka_producer is not None:
            await self.kafka_producer.stop()


def _select_inbound_session_binding(
    connectors: Sequence[Connector],
) -> InboundSessionBinding | None:
    return _single_offer(
        [connector.inbound_session_binding() for connector in connectors],
        "conversation.inbound_session_provider_ambiguous",
    )


def _select_traversal_notice_hook(connectors: Sequence[Connector]) -> TraversalNoticeHook | None:
    return _single_offer(
        [connector.traversal_notice_hook() for connector in connectors],
        "runtime.traversal_notice_hook_ambiguous",
    )


def _select_traversal_export_hook(connectors: Sequence[Connector]) -> TraversalExportHook | None:
    return _single_offer(
        [connector.traversal_export_hook() for connector in connectors],
        "runtime.traversal_export_hook_ambiguous",
    )


def _select_chat_signals_hook(connectors: Sequence[Connector]) -> ChatSignalsHook | None:
    return _single_offer(
        [connector.chat_signals_hook() for connector in connectors],
        "runtime.chat_signals_hook_ambiguous",
    )


def _select_guardrail_rules_source(
    connectors: Sequence[Connector],
) -> GuardrailRulesSource | None:
    return _single_offer(
        [connector.guardrail_rules_source() for connector in connectors],
        "conversation.guardrail_rules_source_ambiguous",
    )


def _single_offer[T](offers: Sequence[T | None], ambiguous_event: str) -> T | None:
    """The one connector's offer of a server-wide hook; none when several offer one."""
    offered = [offer for offer in offers if offer is not None]
    if len(offered) > 1:
        log.warning(ambiguous_event, count=len(offered))
    return offered[0] if len(offered) == 1 else None


def build_conversation_engine(
    container: Container,
    graphs: GraphRegistry,
    *,
    connectors: Sequence[Connector] | None = None,
    human: HumanThread | None = None,
    owner: str | None = None,
    outcome_observer: OutcomeListener | None = None,
    reader: Reader | None = None,
    graph_refresher: GraphRefresher | None = None,
    operation_fault: OperationFault | None = None,
    wrap_runtime: Callable[[GraphRuntime], GraphRuntime] | None = None,
    start_inputs: StartInputs | None = None,
    consent_check: ConsentCheck | None = None,
    placer: Placer | None = None,
    value_reader: ValueReader | None = None,
    line_phraser: LinePhraser | None = None,
    choice_check: ChoiceCheck | None = None,
    second_reader: Reader | None = None,
) -> ConversationEngine:
    """Tools + model scope and extractor + the runtime with the conversation
    layer's background listener and `conversation` variable + the use cases.
    `outcome_observer` also sees every outcome, after the conversation layer's listener (the
    simulator's traversal tracker). `wrap_runtime` wraps the runtime the use cases start
    and drive runs with (the simulator's scenario start inputs); `start_inputs`
    replaces the production `DeclaredStartInputs` (tests), `consent_check` the production
    `ModelConsentCheck` (tests), `placer` the production `ModelPlacer` (tests), `value_reader`
    the production `ModelValueReader` (tests), `line_phraser` the production
    `ModelLinePhraser` (tests and scenarios: `ConfiguredLines`), `choice_check` the production
    `ModelChoiceCheck` (tests), and `second_reader` the deeper reading (tests)."""
    settings = container.settings
    worker = owner or settings.runtime.worker_id or _worker_name(container.ids)
    producer = build_kafka_producer(settings)
    tools = build_tools(
        container,
        connectors=connectors,
        correlation_listener=build_unmatched_delivery(container),
        operation_fault=operation_fault,
        contact_phone=build_contact_phone(container, producer),
    )
    hooks = configured_extension_hooks(settings)
    operation = settings.conversation.customer_context.operation
    customer_context_source: CustomerContextSource = (
        NoCustomerContext()
        if operation is None
        else OperationCustomerContext(
            operation,
            tools.gateway,
            container.clock,
            container.tracer,
            snapshots=PrefetchSnapshots(container.uow_factory),
            max_age_s=settings.conversation.customer_context.max_age_s,
        )
    )
    assembly = ConversationAssembly(
        ConversationPorts(
            settings=settings.conversation,
            tenant_id=settings.runtime.tenant_id,
            uow_factory=container.uow_factory,
            clock=container.clock,
            ids=container.ids,
            graphs=graphs,
            model_client=container.models.client,
            agent_runner=container.models.agent_runner,
            reading_chain=build_model_chain(settings.models),
            reading_budget=ReadingBudget(**settings.models.reading.model_dump()),
            second_reading=build_second_reading(settings.models),
            human=human or build_task_thread(container),
            owner=worker,
            tracer=container.tracer,
            customer_context_source=customer_context_source,
            tool_gateway=tools.gateway,
            greeting_identity_operation=select_greeting_identity(tools.connectors, tools.gateway),
            inbound_session_binding=_select_inbound_session_binding(tools.connectors),
            vocabulary=graph_extensions(hooks).vocabulary,
        ),
        line_phraser=line_phraser,
    )
    # Objective status follows its runs, in each wake's final unit of work.
    listener = CaseStatusListener(assembly.listener, clock=container.clock)
    bundle = build_runtime(
        container,
        graphs,
        listener=listener
        if outcome_observer is None
        else ObservedOutcomeListener(listener, outcome_observer),
        conversation_context=assembly.context,
        tool_scope=tools.scope,
        model_scope=node_model_scope(container),
        extractor=model_slot_extractor(),
        extension_hooks=hooks,
        owner=worker,
        graph_refresher=graph_refresher,
        message_phraser=assembly.message_phraser,
        traversal_notice=_select_traversal_notice_hook(tools.connectors),
    )
    runtime: GraphRuntime = bundle.runtime if wrap_runtime is None else wrap_runtime(bundle.runtime)
    use_cases = assembly.connect(
        runtime,
        reader=reader,
        start_inputs=start_inputs,
        consent_check=consent_check,
        placer=placer,
        value_reader=value_reader,
        choice_check=choice_check,
        second_reader=second_reader,
    )
    return ConversationEngine(
        runtime=bundle,
        tools=tools,
        handle_turn=use_cases.handle_turn,
        start_conversation=use_cases.start_conversation,
        router=use_cases.router,
        customer_contexts=assembly.customer_contexts,
        guardrails=assembly.guardrails,
        kafka_producer=producer,
    )


def build_kafka_producer(settings: Settings) -> RecordProducer | None:
    """The Kafka producer when the channel is enabled (it connects on first use)."""
    return create_kafka_producer(settings.kafka) if settings.kafka.enabled else None


def build_contact_phone(
    container: Container, producer: RecordProducer | None
) -> ContactPhonePublisher | None:
    """`engine.contact.set_phone` tells the platform through Kafka for the web channel."""
    kafka = container.settings.kafka
    web_channel = kafka.channel_map.get("WEB")
    if producer is None or web_channel is None:
        return None
    return KafkaContactPhonePublisher(
        web_channel=web_channel,
        uow_factory=container.uow_factory,
        producer=producer,
        topic=kafka.outbound_topic,
    )


class ObservedOutcomeListener:
    """Hands each outcome to `listener`, then to `observer` (same unit of work)."""

    def __init__(self, listener: OutcomeListener, observer: OutcomeListener) -> None:
        self._listener = listener
        self._observer = observer

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        await self._listener.on_messages(uow, event)
        await self._observer.on_messages(uow, event)

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        await self._listener.on_outcome(uow, event)
        await self._observer.on_outcome(uow, event)


def build_reply_speaker(container: Container) -> tuple[ReplySpeaker, SpeakingProfile] | None:
    """The speaking step of the Kafka channels, or None when
    `conversation.speaking.enabled` is off: replies then go out as their source text."""
    speaking = container.settings.conversation.speaking
    if not speaking.enabled:
        return None
    profile = load_speaking_profile(Path(speaking.profile_file))
    speaker = ModelReplySpeaker(
        client=container.models.client,
        profile=profile,
        tenant_id=container.settings.runtime.tenant_id,
        timeout_s=speaking.timeout_s,
        attempt_timeout_s=speaking.attempt_timeout_s,
        spoken_timeout_s=speaking.spoken_timeout_s,
    )
    log.info(
        "speaking.configured",
        prompt_ref=profile.prompt_ref,
        default_language=speaking.default_language,
        timeout_s=speaking.timeout_s,
        attempt_timeout_s=speaking.attempt_timeout_s,
        spoken_timeout_s=speaking.spoken_timeout_s,
        tier_timeout_s=container.settings.models.speaking.timeout_s,
    )
    return speaker, profile


def build_outbox_delivery(
    container: Container, channel: ChannelDelivery, *, prepare: PrepareReplies | None = None
) -> OutboxDelivery:
    """The outbox loop for one channel (call `deliver_pending()` per tick). `prepare` is the
    channel's hook for work that must run outside a unit of work before delivery."""
    conversation = container.settings.conversation
    return OutboxDelivery(
        uow_factory=container.uow_factory,
        clock=container.clock,
        channel=channel,
        settings=DeliverySettings(
            retry_after=timedelta(seconds=conversation.delivery_retry_s),
            max_attempts=conversation.delivery_max_attempts,
        ),
        prepare=prepare,
    )


class _ChatSession:
    """`ChatSession` for `rengine chat`: the engine in this process on the dev Postgres."""

    def __init__(
        self, *, engine: ConversationEngine, delivery: OutboxDelivery, ids: IdGenerator
    ) -> None:
        self._engine = engine
        self._delivery = delivery
        self._ids = ids

    async def start(self, *, user_key: str, new: bool) -> None:
        await self._engine.start_conversation(channel=CLI_CHANNEL, user_key=user_key, new=new)

    async def send(self, message: InboundMessage) -> None:
        await self._engine.handle_turn(message)

    async def deliver(self) -> int:
        return await self._delivery.deliver_pending()

    def new_message_id(self) -> str:
        return f"cli-{self._ids.new().hex}"


@asynccontextmanager
async def chat_session(sink: ChatSink, fixture: str | None) -> AsyncIterator[ChatSession]:
    """`rengine chat`: engine + background worker loop (timers, signals, recovery) whose
    ticks also print background replies. `fixture` loads a mock scenario first."""
    settings = Settings()
    if fixture is not None:
        load_mock_scenario(settings.conversation.chat_mock_url, fixture)
    container = build_container(settings)
    warn_if_wakes_exceed_pool(settings)
    graphs = GraphRegistry()
    loader = build_graph_loader(container, graphs)
    engine = build_conversation_engine(container, graphs, graph_refresher=loader)
    delivery = build_outbox_delivery(container, CliDelivery(sink))
    stop = asyncio.Event()

    async def on_tick(_: SweepReport) -> None:
        await delivery.deliver_pending()

    try:
        async with (
            keep_graphs_loaded(container, graphs, loader=loader, require_special=True),
            keep_checks_running(container),
            keep_guardrails_fresh(settings.conversation, engine),
        ):
            worker = asyncio.create_task(
                run_worker(
                    engine.runtime.sweepers,
                    container.notifier,
                    poll_interval_s=settings.runtime.poll_interval_s,
                    stop=stop,
                    on_tick=on_tick,
                )
            )
            try:
                yield _ChatSession(engine=engine, delivery=delivery, ids=container.ids)
            finally:
                stop.set()
                await worker
    finally:
        await engine.aclose()
        await container.aclose()


async def run_engine_worker() -> None:
    """`rengine worker` on the dev Postgres: runs until cancelled (Ctrl-C)."""
    settings = Settings()
    container = build_container(settings)
    warn_if_wakes_exceed_pool(settings)
    graphs = GraphRegistry()
    loader = build_graph_loader(container, graphs)
    engine = build_conversation_engine(container, graphs, graph_refresher=loader)
    require_own_secrets(settings, engine.tools.connectors)
    on_tick = build_worker_tick(container)

    try:
        async with (
            keep_graphs_loaded(container, graphs, loader=loader),
            keep_checks_running(container),
            keep_exports_running(container, graphs, engine.tools.connectors),
            keep_chat_signals_sent(container, engine.tools.connectors),
        ):
            await run_worker(
                engine.runtime.sweepers,
                container.notifier,
                poll_interval_s=settings.runtime.poll_interval_s,
                stop=asyncio.Event(),
                on_tick=on_tick,
            )
    finally:
        await engine.aclose()
        await container.aclose()


async def run_kafka_channel() -> None:
    """`rengine kafka run`: Kafka intake plus the outbox delivery loop of every mapped channel,
    until cancelled (Ctrl-C). Needs `RE_KAFKA__ENABLED=true`."""
    settings = Settings()
    if not settings.kafka.enabled:
        raise SystemExit("the Kafka channel is off: set RE_KAFKA__ENABLED=true")
    kafka = settings.kafka
    if settings.tools.target != "local" and not kafka.dead_letter_topic:
        raise SystemExit("RE_KAFKA__DEAD_LETTER_TOPIC is required outside local")
    container = build_container(settings)
    warn_if_wakes_exceed_pool(settings)
    graphs = GraphRegistry()
    loader = build_graph_loader(container, graphs)
    engine = build_conversation_engine(container, graphs, graph_refresher=loader)
    require_own_secrets(settings, engine.tools.connectors)
    producer = engine.kafka_producer
    if producer is None:
        raise SystemExit("the Kafka producer is not configured")
    speaking = build_reply_speaker(container)
    speaker, profile = speaking if speaking is not None else (None, None)
    web_channel = kafka.channel_map.get(ContactChannel.WEB.value)
    bounded_channels = {
        channel
        for platform, channel in kafka.channel_map.items()
        if platform != ContactChannel.WEB.value
    }
    channels = [
        KafkaDelivery(
            name=channel,
            uow_factory=container.uow_factory,
            producer=producer,
            topic=kafka.outbound_topic,
            clock=container.clock,
            limits=(
                WEB_LIMITS
                if channel == web_channel and channel not in bounded_channels
                else PLATFORM_LIMITS
            ),
            spoken=kafka.channel_map.get(ContactChannel.VOICE.value) == channel,
            speaker=speaker,
            default_language=settings.conversation.speaking.default_language,
            menu_frames=None if profile is None else profile.menu,
            identifier_min_digits=7 if profile is None else profile.identifier_min_digits,
        )
        for channel in sorted(set(kafka.channel_map.values()))
    ]
    deliveries = [
        build_outbox_delivery(
            container, channel, prepare=None if speaker is None else channel.prepare
        )
        for channel in channels
    ]

    async def deliver_all() -> None:
        if speaker is not None:
            # A phone reply must not wait behind another channel's model calls.
            await asyncio.gather(*(delivery.deliver_pending() for delivery in deliveries))
            return
        for delivery in deliveries:
            await delivery.deliver_pending()

    intake = KafkaIntake(
        consumer=create_kafka_consumer(kafka),
        handle=engine.handle_turn,
        channel_map=kafka.channel_map,
        poll_timeout_s=kafka.poll_timeout_s,
        backoff_max_s=kafka.retry_backoff_max_s,
        max_attempts=kafka.max_attempts,
        dead_letter=producer,
        dead_letter_topic=kafka.dead_letter_topic,
        after_turn=deliver_all,
        tracer=container.tracer,
    )
    stop = asyncio.Event()

    async def delivery_loop() -> None:
        while not stop.is_set():
            try:
                await deliver_all()
            except Exception as error:  # a failed pass is retried on the next tick
                log.error("kafka.delivery_pass_failed", error=type(error).__name__)
            await asyncio.sleep(kafka.delivery_poll_s)

    try:
        async with (
            keep_graphs_loaded(container, graphs, loader=loader),
            keep_guardrails_fresh(settings.conversation, engine),
        ):
            sender = asyncio.create_task(delivery_loop())
            try:
                await intake.run(stop)
            finally:
                stop.set()
                await sender
    finally:
        if speaker is not None:
            # Calls that outlived their deadline finish here, so each is audited.
            await speaker.aclose()
        await engine.aclose()
        await container.aclose()


def traversal_report_loader() -> ReportLoader:
    """`rengine traversal show` on the dev Postgres."""

    async def load(traversal_id: TraversalId) -> TraversalReport | None:
        container = build_container(Settings())
        try:
            return await load_traversal_report(container.uow_factory, traversal_id)
        finally:
            await container.aclose()

    return load


# --- events and humans ---------------------------------------------------------------------


def build_conversation_notices(container: Container) -> ConversationNotices:
    tenant_id = container.settings.runtime.tenant_id
    return ConversationNotices(
        uow_factory=container.uow_factory,
        writer=ReplyWriter(clock=container.clock, ids=container.ids, tenant_id=tenant_id),
        tenant_id=tenant_id,
    )


def build_event_sources(settings: Settings) -> EventSourceRegistry:
    """Webhook sources from `settings.events.sources_file` with their `RE_SECRET_*` secrets."""
    return load_event_sources(Path(settings.events.sources_file), settings.events.secrets)


def build_event_intake(
    container: Container, sources: EventSourceRegistry | None = None
) -> EventIntake:
    settings = container.settings
    return EventIntake(
        sources=sources or build_event_sources(settings),
        uow_factory=container.uow_factory,
        notifier=container.notifier,
        clock=container.clock,
        ids=container.ids,
        tenant_id=settings.runtime.tenant_id,
        unmatched_ttl=timedelta(seconds=settings.events.unmatched_ttl_s),
        tracer=container.tracer,
    )


def build_unmatched_delivery(
    container: Container, sources: EventSourceRegistry | None = None
) -> UnmatchedEventDelivery:
    """The `CorrelationRegisteredListener` for the `CorrelationRegistrar` (early events)."""
    return UnmatchedEventDelivery(
        sources=sources or build_event_sources(container.settings),
        clock=container.clock,
        ids=container.ids,
    )


def build_traversal_exporter(
    container: Container, graphs: GraphRegistry, connectors: Sequence[Connector]
) -> TraversalExporter | None:
    """The scheduled export of changed traversals; None when no connector wants it."""
    hook = _select_traversal_export_hook(connectors)
    if hook is None:
        return None
    settings = container.settings.runtime
    return TraversalExporter(
        hook,
        uow_factory=container.uow_factory,
        graphs=graphs,
        clock=container.clock,
        tenant_id=settings.tenant_id,
        schedule=ExportSchedule(
            interval=timedelta(seconds=settings.traversal_export_interval_s),
            retry_after=timedelta(seconds=settings.traversal_export_retry_s),
            timeout=timedelta(seconds=settings.traversal_export_timeout_s),
            page_size=settings.traversal_export_page_size,
        ),
    )


@asynccontextmanager
async def keep_exports_running(
    container: Container, graphs: GraphRegistry, connectors: Sequence[Connector]
) -> AsyncIterator[None]:
    """Send the traversal export in the background while the context is open. Exiting cancels a
    page in progress; it is sent again once its lease expires."""
    exporter = build_traversal_exporter(container, graphs, connectors)
    if exporter is None:
        yield
        return
    stop = asyncio.Event()
    task = asyncio.create_task(
        exporter.run(poll_interval_s=container.settings.runtime.poll_interval_s, stop=stop),
        name="traversal-export",
    )
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@asynccontextmanager
async def keep_chat_signals_sent(
    container: Container, connectors: Sequence[Connector]
) -> AsyncIterator[None]:
    """Send new moods and guardrail hits in the background while the context is open."""
    settings = container.settings.runtime
    hook = _select_chat_signals_hook(connectors)
    if hook is None or settings.chat_signals_interval_s == 0:
        yield
        return
    sender = ChatSignalSender(
        hook,
        uow_factory=container.uow_factory,
        clock=container.clock,
        tenant_id=settings.tenant_id,
    )
    stop = asyncio.Event()
    task = asyncio.create_task(
        sender.run(interval_s=settings.chat_signals_interval_s, stop=stop), name="chat-signals"
    )
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@asynccontextmanager
async def keep_guardrails_fresh(
    settings: ConversationSettings, engine: ConversationEngine
) -> AsyncIterator[None]:
    """Take the live guardrail rules in the background while the context is open, in
    every process that reads customer messages. Turns never wait for it."""
    source = _select_guardrail_rules_source(engine.tools.connectors)
    if source is None:
        yield
        return
    task = asyncio.create_task(
        engine.guardrails.run(
            source,
            interval_s=settings.guardrails_refresh_s,
            timeout_s=settings.guardrails_timeout_s,
        ),
        name="guardrail-refresh",
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def build_worker_tick(container: Container) -> TickHook:
    """What `rengine worker` does after each sweep: expire unmatched inbox events and
    correlations past their TTL."""
    reconciler = build_inbox_reconciler(container)
    expirer = CorrelationExpirer(
        uow_factory=container.uow_factory,
        clock=container.clock,
        batch_size=container.settings.runtime.batch_size,
    )

    async def on_tick(_: SweepReport) -> None:
        await reconciler.expire_due()
        await expirer.expire_due()

    return on_tick


def build_inbox_reconciler(container: Container) -> InboxReconciler:
    return InboxReconciler(
        uow_factory=container.uow_factory,
        clock=container.clock,
        batch_size=container.settings.runtime.batch_size,
    )


def build_human_tasks(container: Container) -> HumanTasks:
    return HumanTasks(
        uow_factory=container.uow_factory,
        notifier=container.notifier,
        clock=container.clock,
        ids=container.ids,
        tenant_id=container.settings.runtime.tenant_id,
    )


def build_task_thread(container: Container) -> TaskThread:
    """The port the conversation layer uses to append customer turns to the active task while an
    agent owns it."""
    return TaskThread(clock=container.clock, ids=container.ids)


@asynccontextmanager
async def human_task_services() -> AsyncIterator[HumanTasks]:
    """`rengine task …` on the dev Postgres."""
    container = build_container(Settings())
    try:
        yield build_human_tasks(container)
    finally:
        await container.aclose()


# --- web channel (the web demo) --------------------------------------------------------------


def build_web_chat(container: Container, engine: ConversationEngine) -> WebChat:
    """The `web` channel's use cases over the conversation engine (`/v1/chat/*`)."""
    delivery = build_outbox_delivery(container, WebFeedDelivery())
    return WebChat(
        handle_turn=engine.handle_turn,
        start_conversation=engine.start_conversation,
        deliver_pending=delivery.deliver_pending,
        uow_factory=container.uow_factory,
        tenant_id=container.settings.runtime.tenant_id,
        feed_limit=container.settings.web.feed_limit,
    )


def build_chat_history(container: Container) -> ChatHistory:
    """Stored chats read back, and saved ones (`/v1/chat/conversations`, `saved`, `shared`)."""
    return ChatHistory(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        tenant_id=container.settings.runtime.tenant_id,
    )


def web_static_dir(settings: Settings) -> Path | None:
    """The chat page directory when configured and present (else no page is served)."""
    configured = settings.web.static_dir
    if configured is None or not (Path(configured) / "index.html").is_file():
        return None
    return Path(configured)


# --- graph builder API ---------------------------------------------------------------


class BuilderNotLocal(EngineError):
    """The builder API is enabled but `engine-api` is configured to serve a non-loopback host.
    It has no authentication, so it is never offered beyond this machine."""


def require_local_builder(settings: Settings) -> None:
    """Raise `BuilderNotLocal` when the builder API is enabled on a non-loopback bind host.
    With a trusted proxy the bind host may instead be one private IP literal (the
    interface that proxy reaches; never `0.0.0.0`): every request is still checked per
    request, and only the proxy's are judged on the client it names."""
    builder = settings.builder
    if not builder.enabled or is_loopback(builder.bind_host):
        return
    if builder.trusted_proxy is not None and is_private_ip(builder.bind_host):
        return
    raise BuilderNotLocal(
        f"RE_BUILDER__ENABLED=true but RE_BUILDER__BIND_HOST={builder.bind_host!r} is not "
        "a loopback address: the builder API has no auth and serves this machine only. "
        "Serve engine-api on 127.0.0.1 (uvicorn --host 127.0.0.1, and set "
        "RE_BUILDER__BIND_HOST to match) or disable the builder. Behind a trusted proxy "
        "(RE_BUILDER__TRUSTED_PROXY), bind one private IP, never 0.0.0.0."
    )


class PublishedSecretInUse(EngineError):
    """A webhook secret still has its published development value although the engine is
    reachable from, or works for, more than this machine: anyone could sign an event."""


def require_own_secrets(settings: Settings, connectors: Sequence[Connector] = ()) -> None:
    """Raise `PublishedSecretInUse` when a `RE_SECRET_*` is a published value and the engine is
    served on, or a connector calls, an address that is not local. Local is loopback, the
    private address a trusted proxy reaches, and a bare host name (a compose service)."""
    published = published_secrets(settings)
    if not published:
        return
    builder = settings.builder
    served_locally = is_loopback(builder.bind_host) or (
        builder.trusted_proxy is not None and is_private_ip(builder.bind_host)
    )
    reasons = [] if served_locally else [f"RE_BUILDER__BIND_HOST is {builder.bind_host!r}"]
    for connector in connectors:
        described = connector.connection_description()
        host = urlsplit(described.endpoint or "").hostname
        if host is not None and not _is_local_name(host):
            reasons.append(f"connector '{connector.package}' calls {host!r}")
    if reasons:
        raise PublishedSecretInUse(
            f"{', '.join(published)}: still the published development value, but "
            f"{' and '.join(reasons)}. Set a long random secret here and at the sender."
        )


def published_secrets(settings: Settings) -> list[str]:
    """The names of the webhook secrets that still have a published development value."""
    return sorted(
        name
        for name, secret in settings.events.secrets.items()
        if secret.get_secret_value().startswith(PUBLISHED_SECRET_PREFIX)
    )


def _is_local_name(host: str) -> bool:
    if ip_literal(host) is not None:
        return is_loopback(host)
    return "." not in host or host.endswith(".localhost")


def graph_extensions(hooks: Sequence[GraphExtensionHook]) -> GraphExtensions:
    """The registries `hooks` fill (types, tools, functions, vocabulary), as the validator
    sees them."""
    extensions = GraphExtensions()
    for hook in hooks:
        hook(extensions)
    return extensions


def build_builder_services(
    container: Container,
    registry: GraphRegistry,
    loader: GraphCatalogLoader,
    *,
    checker: ScenarioChecker | None,
    extension_hooks: Sequence[GraphExtensionHook] | None = None,
    preview_worlds: PreviewWorlds | None = None,
    connected_test_worlds: ConnectedTestWorlds | None = None,
    connectors: Sequence[Connector] = (),
) -> BuilderServices:
    """The builder API's services over this process's live registry, loader (the validator's
    read-through refresher) and graph-change notifier. `checker` is the publish gate's
    scenario checker (`load_scenario_checker`); None refuses check requests. `preview_worlds`
    builds preview worlds (`load_preview_worlds`); None refuses previews.
    `connectors` are the ones this process's tool gateway runs (the Connections page)."""
    settings = container.settings
    tenant_id = settings.runtime.tenant_id
    target = TargetEnvironment(settings.tools.target)
    hooks = configured_extension_hooks(settings) if extension_hooks is None else extension_hooks
    validator = CandidateValidator(
        registry=registry,
        env=build_graph_validation_env(target=target, extension_hooks=hooks),
        tenant_id=tenant_id,
        refresher=loader,
    )
    admin = build_graph_admin(container)
    catalog = CatalogService(
        extensions=graph_extensions(hooks),
        registry=registry,
        event_sources=build_event_sources(settings),
        teams=load_teams(Path(settings.builder.teams_file)),
        runnable_node_types=runnable_node_types(),
        uow_factory=container.uow_factory,
        tenant_id=tenant_id,
    )
    drafts = DraftService(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        tenant_id=tenant_id,
    )
    coverage = CoverageService(
        container.uow_factory,
        tenant_id,
        CompileEnv(validator.env.expressions, validator.env.templates),
    )
    fixtures = FixtureService(
        container.uow_factory,
        tenant_id,
        container.ids,
        load_fixture_synthesizer(settings),
        (lambda: container.models.client) if settings.models.google_api_key is not None else None,
        preview_worlds=preview_worlds,
    )
    return BuilderServices(
        catalog=catalog,
        drafts=drafts,
        validation=ValidationService(uow_factory=container.uow_factory, validator=validator),
        checks=build_check_service(container, checker, validator=validator),
        coverage=coverage,
        fixtures=fixtures,
        suggestions=SuggestionService(
            uow_factory=container.uow_factory,
            tenant_id=tenant_id,
            ids=container.ids,
            drafts=drafts,
            coverage=coverage,
            events=(
                lambda: (
                    runnable_event_sources(
                        catalog.event_sources(), checker.supported_event_statuses()
                    )
                    if isinstance(checker, ScenarioEventSupport)
                    else catalog.event_sources()
                )
            ),
            fixtures=fixtures,
            status_controls=checker.status_controls()
            if isinstance(checker, ScenarioStatusSupport)
            else (),
            generation_use_model=settings.builder.generation_use_model,
            utterances=UtteranceService(
                lambda: container.models.client,
                tenant_id,
                configured=settings.models.google_api_key is not None,
            ),
        ),
        publishing=PublishService(
            uow_factory=container.uow_factory,
            validator=validator,
            clock=container.clock,
            ids=container.ids,
            notifier=container.graph_notifier,
            tenant_id=tenant_id,
        ),
        usage=UsageService(
            uow_factory=container.uow_factory, lifecycle=admin.lifecycle, tenant_id=tenant_id
        ),
        lifecycle=admin.lifecycle,
        exporter=admin.exporter,
        previews=build_preview_service(container, validator, preview_worlds, connected_test_worlds),
        connections=ConnectionsService(
            connectors=connectors,
            extensions=graph_extensions(hooks),
            extension_hooks=[hook_name(hook) for hook in hooks],
            uow_factory=container.uow_factory,
            clock=container.clock,
            tenant_id=tenant_id,
            target=target,
        ),
        translation=TranslationService(
            client=lambda: container.models.client,
            model_configured=settings.models.google_api_key is not None,
            tenant_id=tenant_id,
        ),
        default_target=target,
    )


def hook_name(hook: GraphExtensionHook) -> str:
    """`package.module:function` of an extension hook, as `RE_TOOLS__EXTENSION_HOOKS` names it."""
    module = getattr(hook, "__module__", None) or "?"
    name = getattr(hook, "__qualname__", None) or type(hook).__qualname__
    return f"{module}:{name}"


def build_preview_service(
    container: Container,
    validator: CandidateValidator,
    worlds: PreviewWorlds | None,
    connected_worlds: ConnectedTestWorlds | None = None,
) -> PreviewService:
    """Preview sessions over the live store (read-only) and this process's `PreviewSessions`
    (worlds live in `engine-api` memory, capped by the builder settings)."""
    settings = container.settings
    builder = settings.builder
    tenant_id = settings.runtime.tenant_id
    return PreviewService(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        planner=PreviewPlanner(
            validator=validator, tenant_id=tenant_id, pinned=special_graph_refs(settings)
        ),
        worlds=worlds,
        connected_worlds=connected_worlds,
        sessions=PreviewSessions(
            PreviewLimits(
                ttl=timedelta(seconds=builder.preview_ttl_s),
                max_sessions=builder.preview_max_sessions,
                max_turns=builder.preview_max_turns,
            )
        ),
        tenant_id=tenant_id,
        model_configured=settings.models.google_api_key is not None,
        transcript_retention=timedelta(days=builder.transcript_retention_days),
    )


def _log_sweeper_end(task: "asyncio.Task[None]") -> None:
    if not task.cancelled() and task.exception() is not None:
        error = task.exception()
        log.error("preview.sweeper.died", error=type(error).__name__, detail=str(error))


@asynccontextmanager
async def keep_previews_swept(
    previews: PreviewService, *, every_s: float
) -> AsyncIterator[PreviewService]:
    """End idle previews and delete transcripts past their retention every `every_s` while
    the context is open (the `engine-api` lifespan); on exit, close
    every preview world (saving its transcript)."""

    stopping = asyncio.Event()

    async def sweep_forever() -> None:
        while not stopping.is_set():
            with suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), timeout=every_s)
            if stopping.is_set():
                return
            try:
                await previews.sweep()
                await previews.forget_old_transcripts()
            except Exception as error:
                # A world that fails to close must not stop the sweep of the others.
                log.warning("preview.sweep_failed", error=type(error).__name__, detail=str(error))

    task = asyncio.create_task(sweep_forever(), name="preview-sweeper")
    task.add_done_callback(_log_sweeper_end)
    try:
        yield previews
    finally:
        # Stop between sweeps, never inside one: a sweep that is saving an expired chat's
        # transcript finishes first, since that chat is no longer open for `aclose`.
        stopping.set()
        await task
        await previews.aclose()


def runnable_node_types() -> frozenset[str]:
    """Node types with an executor in this process: the core set plus the tool (`FETCH`,
    `ACT`) and model (`EXTRACT`, `AGENT`) modules this module imports, which register theirs."""
    return core_executor_registry().node_types()


def builder_cors_rule(settings: Settings) -> CorsRule:
    """CORS for `/v1/builder` only from `RE_BUILDER__CORS_ORIGINS` (none by default)."""
    return CorsRule(
        prefix=BUILDER_PREFIX,
        origins=tuple(settings.builder.cors_origins),
        methods=("GET", "POST", "PUT", "DELETE"),
        headers=("Content-Type", "If-Match", "X-Actor", CLIENT_HEADER),
        expose_headers=("ETag", "Location", "X-Paths-Truncated"),
    )


def builder_policy(settings: Settings) -> LocalOnlyPolicy:
    """The builder API's local-only rule: loopback `Host` names plus
    `RE_BUILDER__ALLOWED_HOSTS`, cross-origin changes only from `RE_BUILDER__CORS_ORIGINS`,
    bodies up to `RE_BUILDER__MAX_BODY_BYTES`, and the trusted proxy when
    `RE_BUILDER__TRUSTED_PROXY` names one."""
    builder = settings.builder
    return LocalOnlyPolicy.of(
        allowed_hosts=builder.allowed_hosts,
        allowed_origins=builder.cors_origins,
        max_body_bytes=builder.max_body_bytes,
        trusted_proxy=builder.trusted_proxy,
        trusted_clients=builder.trusted_proxy_clients,
    )


def chat_policy(settings: Settings) -> LocalOnlyPolicy:
    """`/v1/chat` under the builder's rule: the same hosts and trusted proxy, with the page
    origins of `RE_WEB__CORS_ORIGINS`."""
    builder = settings.builder
    return LocalOnlyPolicy.of(
        api=CHAT_POLICY.api,
        needs_client_header=CHAT_POLICY.needs_client_header,
        guards_reads=CHAT_POLICY.guards_reads,
        allowed_hosts=builder.allowed_hosts,
        allowed_origins=settings.web.cors_origins,
        trusted_proxy=builder.trusted_proxy,
        trusted_clients=builder.trusted_proxy_clients,
    )


# --- engine-api -----------------------------------------------------------------------------


def create_engine_api() -> FastAPI:
    """uvicorn factory for `engine-api` (Procfile, port 8080): see `build_engine_api`. The
    loopback rule of the builder API is checked before anything is built."""
    settings = Settings()
    require_local_builder(settings)
    require_own_secrets(settings)
    return build_engine_api(build_container(settings))


def build_engine_api(
    container: Container,
    *,
    connectors: Sequence[Connector] | None = None,
    checker: ScenarioChecker | None = None,
    preview_worlds: PreviewWorlds | None = None,
    connected_test_worlds: ConnectedTestWorlds | None = None,
) -> FastAPI:
    """`engine-api` over `container`: webhook intake, the `web` chat API and page, and
    with `RE_BUILDER__ENABLED` the builder API (local only). The container connects
    lazily; the conversation engine and container close on shutdown. Background wakes are
    the worker's (`rengine worker`); turns run in this process. Graphs load from the database
    on startup and reload in the background. `checker` overrides the configured
    scenario checker and `preview_worlds` the configured preview-world adapter (tests)."""
    settings = container.settings
    require_local_builder(settings)
    graphs = GraphRegistry()
    loader = build_graph_loader(container, graphs)
    engine = build_conversation_engine(
        container, graphs, connectors=connectors, graph_refresher=loader
    )
    require_own_secrets(settings, engine.tools.connectors)

    routers = [
        create_webhook_router(
            build_event_intake(container),
            local_hosts={settings.builder.bind_host} if published_secrets(settings) else None,
        ),
        create_chat_router(build_web_chat(container, engine), chat_policy(settings)),
        create_chat_history_router(build_chat_history(container), chat_policy(settings)),
    ]
    messages = load_messages(
        Path(settings.conversation.messages_dir), settings.conversation.language
    )
    if messages.notices:
        notices = build_conversation_notices(container)
        routers.extend(
            create_conversation_notice_router(
                notices,
                name=name,
                definition=definition,
                secret=settings.events.secrets.get(definition.secret_env),
            )
            for name, definition in messages.notices.items()
        )
    cors_rules: list[CorsRule] = []
    services: BuilderServices | None = None
    if settings.builder.enabled:
        services = build_builder_services(
            container,
            graphs,
            loader,
            checker=checker if checker is not None else load_scenario_checker(settings),
            preview_worlds=preview_worlds
            if preview_worlds is not None
            else load_preview_worlds(settings),
            connected_test_worlds=connected_test_worlds
            if connected_test_worlds is not None
            else load_connected_test_worlds(settings),
            connectors=engine.tools.connectors,
        )
        routers.append(create_builder_router(services, builder_policy(settings)))
        cors_rules.append(builder_cors_rule(settings))
        log.warning(
            "builder.api.enabled",
            prefix=BUILDER_PREFIX,
            bind_host=settings.builder.bind_host,
            auth="none",
            cors_origins=list(settings.builder.cors_origins),
            allowed_hosts=list(settings.builder.allowed_hosts),
            trusted_proxy=settings.builder.trusted_proxy,
            trusted_proxy_clients=list(settings.builder.trusted_proxy_clients),
            scenario_checks=services.checks.configured,
            previews=services.previews.configured,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(
                    keep_graphs_loaded(container, graphs, loader=loader, require_special=True)
                )
                await stack.enter_async_context(
                    keep_guardrails_fresh(settings.conversation, engine)
                )
                if services is not None:
                    await stack.enter_async_context(
                        keep_previews_swept(
                            services.previews, every_s=settings.builder.preview_sweep_s
                        )
                    )
                yield
        finally:
            await engine.aclose()
            await container.aclose()

    return create_api_app(
        routers,
        lifespan=lifespan,
        static_dir=web_static_dir(settings),
        cors_origins=settings.web.cors_origins,
        cors_rules=cors_rules,
    )
