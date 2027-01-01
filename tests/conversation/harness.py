"""Conversation-layer test harness: the whole orchestrator in memory on the toy graphs.

Turns go through `HandleTurn` (dedupe, lease, form match, rules, dispatch, compose, outbox).
Typed text that form match does not settle is read by a `ConstructedReader` from readings the
test queues (or `Unread`, as when every model failed): the real form match, word screen and
rules run, only the reading is given (no fake model; the live reading
is tested in `test_reading_cases_live.py`).
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from engine.bootstrap import (
    ConversationEngine,
    build_container,
    build_conversation_engine,
    build_human_tasks,
    build_outbox_delivery,
    configured_extension_hooks,
)
from engine.channels.cli_delivery import CliDelivery
from engine.channels.port import ChannelRendering
from engine.conversation.choice_check import CheckedChoice, ChoiceRequest, ChoiceVerdict
from engine.conversation.consent import Checked, ConsentRequest, ConsentVerdict
from engine.conversation.lines import ConfiguredLines, LinePhraser
from engine.conversation.manager import TurnReply
from engine.conversation.opening import ConversationStarted
from engine.conversation.placement import Placed, Placement, PlacementRequest
from engine.conversation.reader import Attempt, Read, ReadingRequest, Unread
from engine.conversation.reading import Reading
from engine.conversation.start_inputs import StartInputs
from engine.conversation.turn_gateway import Accepted, InboundMessage
from engine.conversation.value_reading import ValueReading, ValueRequest, ValuesRead
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.signal import Signal, SignalKind
from engine.domain.traversal import Traversal, TraversalId
from engine.graph.tools import OpClass
from engine.humans.tasks import HumanTasks
from engine.observability.tracing import Tracer
from engine.persistence.memory.store import MemoryStore
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import OutboxDelivery
from engine.settings import (
    ConversationSettings,
    CustomerContextSettings,
    DatabaseSettings,
    LoggingSettings,
    RuntimeSettings,
    Settings,
)
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, RawResponse, operation
from tests.graph_fixtures import load_registry

REPO = Path(__file__).resolve().parents[2]
GRAPHS = Path(__file__).parent / "fixtures" / "graphs"
CONTACT = "5550000001"


class ContextRequest(BaseModel):
    channel: str
    user_key: str
    conversation_id: UUID


class ContextReply(BaseModel):
    customer_refs: list[str]


class TestContextConnector(Connector):
    __test__ = False
    package = "context_test"

    def __init__(self) -> None:
        self.refs: list[str] | None = []
        self.calls: list[ContextRequest] = []
        self.delay_s = 0.0

    @operation(
        "context_test.lookup", op_class=OpClass.READ, request=ContextRequest, response=ContextReply
    )
    async def lookup(self, request: ContextRequest, _: OperationContext) -> OperationOutcome:
        self.calls.append(request)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.refs is None:
            return ToolError(ToolErrorCategory.NOT_READY)
        return RawResponse(data=ContextReply(customer_refs=self.refs))


class NoReadingQueued(AssertionError):
    pass


class ConstructedReader:
    """Implements `Reader` from the test's queue: a `Reading` (one model call) or `Unread`."""

    def __init__(self) -> None:
        self.readings: deque[Reading | Unread] = deque()
        self.requests: list[ReadingRequest] = []
        self.while_reading: Callable[[], Awaitable[None]] | None = None
        """What else happens while the model reads."""

    async def read(self, request: ReadingRequest) -> Read | Unread:
        self.requests.append(request)
        if self.while_reading is not None:
            await self.while_reading()
        if not self.readings:
            raise NoReadingQueued(f"typed text {request.text!r} needs a queued reading")
        queued = self.readings.popleft()
        if isinstance(queued, Unread):
            return queued
        attempt = Attempt(model_id="constructed", position=0, ms=1, model_calls=1)
        return Read(reading=queued, attempts=(attempt,))


class ConstructedSecondReader(ConstructedReader):
    """The deeper reading from the test's queue; with nothing queued it reads
    nothing (`Unread`), so the first plan stands and tests that never queue one are unchanged."""

    async def read(self, request: ReadingRequest) -> Read | Unread:
        if not self.readings:
            self.requests.append(request)
            return Unread(attempts=())
        return await super().read(request)


GENUINE_YES = ConsentVerdict(
    replies_yes=True,
    asks_for_something=False,
    asks_question=False,
    adds_condition=False,
    confidence=1.0,
)


class ConstructedPlacer:
    """Implements `Placer` from the test's queue: a `Placement`, or None for "no model
    answered in time". With nothing queued nothing is placed."""

    def __init__(self) -> None:
        self.placements: deque[Placement | None] = deque()
        self.requests: list[PlacementRequest] = []

    async def place(self, request: PlacementRequest) -> Placed:
        self.requests.append(request)
        queued = self.placements.popleft() if self.placements else Placement()
        if queued is None:
            return Placed(placement=None, ms=1200, failure="TIMEOUT")
        return Placed(placement=queued, ms=1)


class ConstructedValueReader:
    """Implements `ValueReader` from the test's queue (a `ValueReading`, or None for "no model
    answered in time"); with nothing queued nothing is read. Every request is kept."""

    def __init__(self) -> None:
        self.readings: deque[ValueReading | None] = deque()
        self.requests: list[ValueRequest] = []

    async def read(self, request: ValueRequest) -> ValuesRead:
        self.requests.append(request)
        queued = self.readings.popleft() if self.readings else ValueReading()
        if queued is None:
            return ValuesRead(reading=None, ms=2500, failure="TIMEOUT")
        return ValuesRead(reading=queued, ms=1)


class ConstructedConsent:
    """Implements `ConsentCheck` from the test's queue (no fake model): a verdict,
    or None for "no model answered". With nothing queued the typed yes is a genuine one
    (`GENUINE_YES`), so tests about other things need not queue one; every check is kept."""

    def __init__(self) -> None:
        self.verdicts: deque[ConsentVerdict | None] = deque()
        self.requests: list[ConsentRequest] = []

    async def check(self, request: ConsentRequest) -> Checked:
        self.requests.append(request)
        verdict = self.verdicts.popleft() if self.verdicts else GENUINE_YES
        attempt = Attempt(model_id="constructed", position=0, ms=1, model_calls=1)
        return Checked(
            consents=verdict is not None and verdict.consents,
            verdict=verdict,
            attempts=(attempt,),
        )


GENUINE_CHOICE = ChoiceVerdict(speaks_of_question=True, chooses_option=True, confidence=1.0)


class ConstructedChoice:
    """Implements `ChoiceCheck` from the test's queue (no fake model): a verdict, or
    None for "no model answered". With nothing queued the reading's choice is a genuine one
    (`GENUINE_CHOICE`), so tests about other things need not queue one; every check is kept."""

    def __init__(self) -> None:
        self.verdicts: deque[ChoiceVerdict | None] = deque()
        self.requests: list[ChoiceRequest] = []

    async def check(self, request: ChoiceRequest) -> CheckedChoice:
        self.requests.append(request)
        verdict = self.verdicts.popleft() if self.verdicts else GENUINE_CHOICE
        attempt = Attempt(model_id="constructed", position=0, ms=1, model_calls=1)
        return CheckedChoice(
            chosen=verdict is not None and verdict.chosen, verdict=verdict, attempts=(attempt,)
        )


@dataclass
class Printed:
    conversation_id: UUID
    message: OutboundMessage


@dataclass
class ChatHarness:
    engine: ConversationEngine
    reader: ConstructedReader
    consent: ConstructedConsent
    clock: FrozenClock
    placer: "ConstructedPlacer"
    values: "ConstructedValueReader"
    uow_factory: UnitOfWorkFactory
    customer_context: TestContextConnector
    tasks: HumanTasks
    """The agent side of human tasks (claim, release), as `rengine task` uses it."""
    choice: ConstructedChoice = field(default_factory=ConstructedChoice)
    second: ConstructedSecondReader = field(default_factory=ConstructedSecondReader)
    """The deeper reading: queue a `Reading` here for a message the restated-request rule would re-ask."""
    delivery: OutboxDelivery | None = None
    delivery_log: list[Printed] = field(default_factory=list)
    _counter: int = 0

    async def start(self, *, contact: str = CONTACT, new: bool = False) -> ConversationStarted:
        return await self.engine.start_conversation(channel="cli", user_key=contact, new=new)

    async def say(
        self,
        text: str | None = None,
        *,
        button: str | None = None,
        contact: str = CONTACT,
        msg_id: str | None = None,
        reading: Reading | Unread | None = None,
    ) -> TurnReply:
        if reading is not None:
            self.reader.readings.append(reading)
        self._counter += 1
        return await self.engine.handle_turn(
            InboundMessage(
                channel="cli",
                user_key=contact,
                channel_msg_id=msg_id or f"m{self._counter}",
                text=text,
                button=button,
            )
        )

    async def accept_only(self, message: InboundMessage) -> Accepted:
        """Store an inbound turn without handling it (what a crash after accept leaves)."""
        return await self.engine.handle_turn._gateway.accept(message)

    async def signal(self, traversal_id: TraversalId, *, source: str, key: str) -> None:
        await self.engine.runtime.runtime.signal(
            traversal_id,
            Signal(kind=SignalKind.EVENT, dedupe_key=key, source=source, payload={"status": "OK"}),
        )

    async def advance(self, delta: timedelta) -> None:
        self.clock.advance(delta)
        await self.engine.runtime.sweepers.run_once()

    async def traversal(self, traversal_id: str | UUID | None) -> Traversal:
        assert traversal_id is not None
        async with self.uow_factory() as uow:
            traversal = await uow.traversals.get(TraversalId(UUID(str(traversal_id))))
        assert traversal is not None
        return traversal

    async def delivered(self) -> list[OutboundMessage]:
        """Deliver the outbox and return what was printed since the last call."""
        assert self.delivery is not None
        before = len(self.delivery_log)
        await self.delivery.deliver_pending()
        return [p.message for p in self.delivery_log[before:]]


def texts(messages: tuple[OutboundMessage, ...] | list[OutboundMessage]) -> str:
    return "\n".join(m.text for m in messages)


def choice(messages: tuple[OutboundMessage, ...] | list[OutboundMessage], label: str) -> str:
    for message in messages:
        for option in message.choices:
            if option.label == label:
                return option.payload
    raise AssertionError(f"no choice {label!r} in {[c.label for m in messages for c in m.choices]}")


def conversation_test_settings(database_url: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        db=DatabaseSettings(url=database_url) if database_url else DatabaseSettings(),
        logging=LoggingSettings(level="WARNING"),
        runtime=RuntimeSettings(tenant_id="default"),
        conversation=ConversationSettings(
            safety_dir=str(REPO / "config" / "safety"),
            guardrails_file=str(REPO / "config" / "guardrails" / "policy.en.yaml"),
            claims_file=str(REPO / "config" / "response" / "claims.en.yaml"),
            messages_dir=str(REPO / "config" / "conversation"),
            sentiment_file=str(REPO / "config" / "conversation" / "sentiment.yaml"),
            emergency_graph="toy_alarm@1",
            handoff_graph="toy_handoff@1",
            phrase_with_model=False,
        ),
    )


@asynccontextmanager
async def chat_harness(
    clock: FrozenClock,
    ids: IdGenerator,
    *,
    database_url: str | None = None,
    live_model: bool = False,
    tracer: Tracer | None = None,
    graphs_dir: Path = GRAPHS,
    extension_hooks: Sequence[str] = (),
    start_inputs: StartInputs | None = None,
    typed_consent: str | None = None,
    line_phraser: LinePhraser | None = None,
    voice_handoff_graph: str | None = None,
    voice_handoff_routes: dict[str, str] | None = None,
) -> AsyncIterator[ChatHarness]:
    """The orchestrator on memory repositories, or on Postgres when `database_url` is set.
    `live_model` reads typed text with the real model (Gemini; tests marked `model`).
    `extension_hooks` (`module:function`) register test types and vocabulary;
    `start_inputs` replaces the production fill; `typed_consent` overrides the setting. The placement and value readings read from `ChatHarness.placer`'s and `ChatHarness.values`' queues unless
    `live_model`."""
    settings = conversation_test_settings(database_url)
    context = CustomerContextSettings(operation="context_test.lookup", channels=("CLI",))
    consent_mode = {"typed_consent": typed_consent} if typed_consent is not None else {}
    settings = settings.model_copy(
        update={
            "conversation": settings.conversation.model_copy(
                update={
                    "customer_context": context,
                    "voice_handoff_graph": voice_handoff_graph,
                    "voice_handoff_routes": voice_handoff_routes or {},
                    **consent_mode,
                }
            ),
            "tools": settings.tools.model_copy(update={"extension_hooks": list(extension_hooks)}),
        }
    )
    if live_model:
        settings = settings.model_copy(update={"models": Settings().models})
    container = build_container(
        settings,
        clock=clock,
        ids=ids,
        persistence="postgres" if database_url else "memory",
        configure_logs=False,
        memory_store=None if database_url else MemoryStore(),
    )
    if tracer is not None:
        container = replace(container, tracer=tracer)
    reader = ConstructedReader()
    second = ConstructedSecondReader()
    consent = ConstructedConsent()
    choice = ConstructedChoice()
    placer = ConstructedPlacer()
    values = ConstructedValueReader()
    customer_context = TestContextConnector()
    line_phraser = line_phraser or ConfiguredLines()
    engine = build_conversation_engine(
        container,
        load_registry(graphs_dir, extension_hooks=configured_extension_hooks(settings)),
        connectors=[customer_context],
        owner="test-worker",
        reader=None if live_model else reader,
        start_inputs=start_inputs,
        consent_check=None if live_model else consent,
        choice_check=None if live_model else choice,
        placer=None if live_model else placer,
        value_reader=None if live_model else values,
        line_phraser=None if live_model else line_phraser,
        second_reader=None if live_model else second,
    )
    harness = ChatHarness(
        engine=engine,
        reader=reader,
        second=second,
        consent=consent,
        clock=clock,
        choice=choice,
        placer=placer,
        values=values,
        uow_factory=container.uow_factory,
        customer_context=customer_context,
        tasks=build_human_tasks(container),
    )

    async def sink(cid: UUID, message: OutboundMessage, _: ChannelRendering) -> None:
        harness.delivery_log.append(Printed(cid, message))

    harness.delivery = build_outbox_delivery(container, CliDelivery(sink))
    try:
        yield harness
    finally:
        await engine.aclose()
        await container.aclose()
