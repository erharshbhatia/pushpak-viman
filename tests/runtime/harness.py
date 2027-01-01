"""Runtime test harness: a container (memory or Postgres), graphs, the durable runtime, a
frozen clock, and helpers to open cases, build turns, and drive the worker."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Literal

from engine.bootstrap import Container, RuntimeBundle, build_container, build_runtime
from engine.conversation.listener import ConversationOutcomeListener
from engine.conversation.messages import load_messages
from engine.conversation.replies import Replies
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.contact import Contact, ContactChannel, ContactId
from engine.domain.conversation import (
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationStatus,
)
from engine.domain.ids import IdGenerator
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.timer import Timer
from engine.domain.traversal import Traversal, TraversalId
from engine.domain.traversal_notice import TraversalNoticeHook
from engine.domain.turn import Turn, TurnId
from engine.domain.visit import NodeVisit
from engine.domain.wait import TraversalWait
from engine.expr.unknown import Value
from engine.nodes.registry import ExecutorRegistry
from engine.observability.tracing import Tracer
from engine.persistence.memory.store import MemoryStore
from engine.persistence.ports.uow import UnitOfWork
from engine.response.composer import Composer
from engine.response.outbox import ReplyWriter, payload_message
from engine.routing.catalog import IntentCatalog
from engine.routing.router import Router
from engine.runtime.durable.runtime import DurableGraphRuntime
from engine.runtime.durable.sweepers import SweepReport
from engine.runtime.port import (
    MessagePhraser,
    MessagesEvent,
    OutcomeEvent,
    OutcomeListener,
    SignalAccepted,
    Started,
    StartRequest,
)
from engine.settings import DatabaseSettings, LoggingSettings, RuntimeSettings, Settings
from tests.graph_fixtures import load_registry
from tests.runtime.vocabulary import install_test_vocabulary

FIXTURES = Path(__file__).parent / "fixtures"
TOY = FIXTURES / "toy"
TOY_GRAPH = "toy_survey@1"
BEHAVIOURS = FIXTURES / "behaviours"
NOTICES = FIXTURES / "notices"
CARRIED = FIXTURES / "carried"
CONVERSATION_MESSAGES = Path(__file__).resolve().parents[2] / "config" / "conversation"


@dataclass
class RecordingListener:
    """Records what the runtime reports; with `inner` set, also hands it on (the real
    conversation listener, so messages reach the outbox)."""

    events: list[OutcomeEvent] = field(default_factory=list)
    message_events: list[MessagesEvent] = field(default_factory=list)
    inner: OutcomeListener | None = None

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        self.message_events.append(event)
        if self.inner is not None:
            await self.inner.on_messages(uow, event)

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        self.events.append(event)
        if self.inner is not None:
            await self.inner.on_outcome(uow, event)


@dataclass
class Harness:
    container: Container
    bundle: RuntimeBundle
    clock: FrozenClock
    listener: RecordingListener

    @property
    def runtime(self) -> DurableGraphRuntime:
        return self.bundle.runtime

    @property
    def ids(self) -> IdGenerator:
        return self.container.ids

    async def open_case(self) -> CaseId:
        case_id = CaseId(self.ids.new())
        case = Case(
            case_id=case_id,
            tenant_id=self.container.settings.runtime.tenant_id,
            status=CaseStatus.OPEN,
            owner=CaseOwner.AUTOMATION,
            priority=3,
            version=1,
            opened_at=self.clock.now(),
        )
        async with self.container.uow_factory() as uow:
            await uow.cases.open(case)
            await uow.commit()
        return case_id

    async def start(self, graph: str = TOY_GRAPH, *, case_id: CaseId | None = None) -> Started:
        case = case_id or await self.open_case()
        result = await self.runtime.start_traversal(StartRequest(graph=graph, case_id=case))
        assert isinstance(result, Started), result
        return result

    def turn(self, text: str | None = None, *, button: str | None = None) -> Turn:
        return Turn(id=TurnId(self.ids.new()), text=text, button=button)

    async def traversal_of(self, case_id: CaseId, graph_id: str) -> Traversal:
        async with self.container.uow_factory() as uow:
            found = await uow.traversals.find_open(case_id, graph_id)
        assert found is not None
        return found

    async def open_conversation(self, case_id: CaseId) -> ConversationId:
        """A CLI conversation linked to the case, so the case's messages have somewhere to go."""
        tenant = self.container.settings.runtime.tenant_id
        async with self.container.uow_factory() as uow:
            contact = (
                await uow.contacts.get_or_create(
                    Contact(
                        contact_id=ContactId(self.ids.new()),
                        tenant_id=tenant,
                        channel=ContactChannel.CLI,
                        channel_user_key=f"98{self.ids.new().int % 10**8:08d}",
                        created_at=self.clock.now(),
                    )
                )
            ).value
            conversation = (
                await uow.conversations.open(
                    Conversation(
                        conversation_id=ConversationId(self.ids.new()),
                        tenant_id=tenant,
                        contact_id=contact.contact_id,
                        channel="cli",
                        status=ConversationStatus.OPEN,
                        owner=ConversationOwner.AUTOMATION,
                        started_at=self.clock.now(),
                        last_turn_at=self.clock.now(),
                    )
                )
            ).value
            await uow.cases.link_conversation(
                case_id, conversation.conversation_id, tenant_id=tenant, now=self.clock.now()
            )
            await uow.commit()
        return conversation.conversation_id

    async def outbox_texts(self) -> list[str]:
        """The text of every undelivered outbox row, in delivery order."""
        async with self.container.uow_factory() as uow:
            rows = await uow.outbox.claim_pending(
                channel="cli", now=self.clock.now() + timedelta(days=1), limit=1000
            )
        return [str(payload_message(row.payload).text) for row in rows]

    async def outbox_keys(self) -> list[str]:
        async with self.container.uow_factory() as uow:
            rows = await uow.outbox.claim_pending(
                channel="cli", now=self.clock.now() + timedelta(days=1), limit=1000
            )
        return [row.dedupe_key for row in rows]

    async def tick(self) -> SweepReport:
        return await self.bundle.sweepers.run_once()

    async def advance(self, delta: timedelta) -> SweepReport:
        self.clock.advance(delta)
        return await self.tick()

    async def traversal(self, traversal_id: TraversalId) -> Traversal:
        async with self.container.uow_factory() as uow:
            traversal = await uow.traversals.get(traversal_id)
        assert traversal is not None
        return traversal

    async def signal(
        self,
        traversal_id: TraversalId,
        kind: SignalKind,
        *,
        key: str,
        source: str | None = None,
        payload: Mapping[str, Value] | None = None,
    ) -> SignalAccepted:
        signal = Signal(kind=kind, dedupe_key=key, source=source, payload=payload or {})
        return await self.runtime.signal(traversal_id, signal)

    async def live_timers(self, traversal_id: TraversalId) -> list[Timer]:
        async with self.container.uow_factory() as uow:
            return await uow.timers.list_live(traversal_id, limit=100)

    async def open_wait(self, traversal_id: TraversalId) -> TraversalWait | None:
        async with self.container.uow_factory() as uow:
            return await uow.waits.get_open(traversal_id)

    async def pending_signals(self, traversal_id: TraversalId) -> list[StoredSignal]:
        async with self.container.uow_factory() as uow:
            return await uow.signals.list_pending(traversal_id, limit=100)

    async def visits(self, traversal_id: TraversalId) -> list[NodeVisit]:
        async with self.container.uow_factory() as uow:
            page = await uow.node_visits.list_for_traversal(traversal_id, limit=1000)
        return list(page.items)


def runtime_settings(
    *, database_url: str | None = None, runtime: Mapping[str, object] | None = None
) -> Settings:
    db = DatabaseSettings(url=database_url) if database_url else DatabaseSettings()
    return Settings(
        _env_file=None,
        db=db,
        logging=LoggingSettings(level="WARNING"),
        runtime=RuntimeSettings.model_validate({"busy_wait_s": 0.0, **(runtime or {})}),
    )


@asynccontextmanager
async def harness(
    clock: FrozenClock,
    ids: IdGenerator,
    *,
    backend: Literal["memory", "postgres"] = "memory",
    database_url: str | None = None,
    graphs_dir: Path = TOY,
    executors: ExecutorRegistry | None = None,
    owner: str = "worker-a",
    store: MemoryStore | None = None,
    runtime: Mapping[str, object] | None = None,
    tracer: Tracer | None = None,
    message_phraser: MessagePhraser | None = None,
    traversal_notice: TraversalNoticeHook | None = None,
) -> AsyncIterator[Harness]:
    settings = runtime_settings(database_url=database_url, runtime=runtime)
    container = build_container(
        settings,
        clock=clock,
        ids=ids,
        persistence=backend,
        configure_logs=False,
        memory_store=store,
    )
    if tracer is not None:
        container = replace(container, tracer=tracer)
    registry = load_registry(graphs_dir, extension_hooks=[install_test_vocabulary])
    tenant = settings.runtime.tenant_id
    listener = RecordingListener(
        inner=ConversationOutcomeListener(
            composer=Composer(phraser=None),
            replies=Replies(load_messages(CONVERSATION_MESSAGES)),
            writer=ReplyWriter(clock=clock, ids=ids, tenant_id=tenant),
            graphs=registry,
            router=Router(IntentCatalog.from_graphs(registry.active_roots())),
            tenant_id=tenant,
            clock=clock,
        )
    )
    bundle = build_runtime(
        container,
        registry,
        listener=listener,
        executors=executors,
        owner=owner,
        message_phraser=message_phraser,
        traversal_notice=traversal_notice,
    )
    try:
        yield Harness(container=container, bundle=bundle, clock=clock, listener=listener)
    finally:
        await container.aclose()
