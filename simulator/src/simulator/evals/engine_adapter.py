"""The engine at this commit behind the eval port.

One world per run: memory repositories, a frozen clock, the eval graphs loaded into a
registry, the eval fixture connector, and the production conversation engine with the real
model (no binder is injected, so every typed message goes through the production understanding
path). A file's `world` may instead
load another shared directory, use the tenant's connector on its in-process mock (as
`rengine sim run` does) with a named mock fixture, and write as another channel and mobile;
the conversation engine and the observations are the same. Observations are read from what
the engine stored: the inbound turn's `understanding`, the conversation state, the runs, and
the model-call audit records.

The stored shapes differ before and after the redesign, and this module reads both:

- `turn.understanding`: a `BindingRecord` (`act`, `policy_rule`) before; `TurnUnderstanding`
  (`version: 2`, `plan.rule`, `plan.action`, `plan.records`) after. `routing_of`
  maps each onto `Routing`: a v2 record by its action kind, its rule only explaining a re-ask.
- The question the customer sees: the conversation's own yes/no question (`state.asking`) or
  the active objective's run after the redesign; the focus-stack top before.
- `conversation_state.state`: `focus_stack` + `deferred_intents` before; `objectives`
  (`active`, `paused`, `queued` case ids) after. `objectives_of` reads either.
"""

import asyncio
import time
import zlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from pydantic import JsonValue, SecretStr

from engine.application.builder.ports import InlineFixture
from engine.bootstrap import (
    ConversationEngine,
    build_container,
    build_conversation_engine,
    build_event_intake,
    build_graph_validation_env,
    load_extension_hook,
)
from engine.conversation.consent import CONSENT_PROMPT_VERSION
from engine.conversation.lines import ConfiguredLines
from engine.conversation.payloads import ConversationPayload, PayloadKind, intent_payload
from engine.conversation.placement_prompt import PLACEMENT_PROMPT_VERSION, instructions_for
from engine.conversation.reading_prompt import READING_PROMPT_VERSION
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, TurnDirection
from engine.domain.ids import seeded_id_generator
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import TurnId
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.webhooks import create_webhook_router
from engine.expr.unknown import Unknown
from engine.graph.extensions import GraphExtensionHook
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.graph.validation import GraphReport, validate_many
from engine.models.audit import ModelCallRecord
from engine.nodes.prefill import CONFIRM_PHASE, PHASE, PLACED_RESPONSE
from engine.observability.logging import configure_logging
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.settings import (
    ConversationSettings,
    DatabaseSettings,
    EventSettings,
    LoggingSettings,
    ModelSettings,
    RuntimeSettings,
    Settings,
    ToolSettings,
)
from simulator.driver import ActionFailed
from simulator.evals.fixture_connector import EvalFixtureConnector
from simulator.evals.fixture_connector import install as install_fixture_tools
from simulator.evals.fixture_connector import install_tools as install_fixture_tools_only
from simulator.evals.no_model import EmptyReader, NoChoice, NoConsent
from simulator.evals.port import (
    AskedQuestion,
    EndState,
    ObjectivesView,
    OrchestratorInfo,
    Routing,
    RunView,
    SetupRefused,
    ToolCallView,
    TurnObservation,
    Unavailable,
)
from simulator.evals.spec import GRAPH_SETS, Connector, MockFixtureSpec, WorldSpec
from simulator.harness.buttons import ShownChoice, resolve_button
from simulator.harness.engine import ENGINE_URL
from simulator.harness.settle import settle
from simulator.harness.tracker import TraversalTracker
from simulator.provider import configured_provider

FIXTURE_HOOK = "simulator.evals.fixture_connector:install"
FIXTURE_TOOLS_HOOK = "simulator.evals.fixture_connector:install_tools"
"""A tenant world: the fixture tools without their vocabulary (the tenant's hook has its own)."""
START_AT = datetime(2026, 12, 1, 5, 30, tzinfo=UTC)
"""11:00 in India: inside the opening hours the fixture graphs mention."""
EMERGENCY_GRAPH = "ev_alarm@1"
HANDOFF_GRAPH = "ev_person@1"
GRAPH_FILE = "graph.yaml"
CONVERSATION_QUESTION = "conversation"
"""The graph name reported for the conversation's own yes/no question."""


def eval_settings(
    repo: Path, model_id: str | None, world: WorldSpec | None = None, *, model: bool = True
) -> Settings:
    """Engine settings for an eval world. `GOOGLE_API_KEY` comes from the environment;
    `model_id` replaces the orchestrator tier's model (`models.binding`: the
    primary model of the reading). A `tenant_mock` world adds the
    tenant's tools and the webhook secrets its mock signs with, as the scenario harness
    does (`harness_settings`)."""
    world = world or WorldSpec()
    env = Settings()
    models = env.models
    if not model:  # `--no-model`: no key, so no node or reading can reach the model
        models = models.model_copy(update={"google_api_key": None})
    if model_id is not None:
        models = _with_model(models, model_id)
    tenant = configured_provider() if world.connector is Connector.TENANT_MOCK else None
    return Settings(
        _env_file=None,
        db=DatabaseSettings(),
        logging=LoggingSettings(level="WARNING"),
        runtime=RuntimeSettings(tenant_id="default", busy_wait_s=0.0, wake_concurrency=1),
        tools=ToolSettings(
            extension_hooks=[FIXTURE_TOOLS_HOOK, tenant.extension_hook]
            if tenant
            else [FIXTURE_HOOK],
            connectors=[],
        ),
        conversation=ConversationSettings(
            safety_dir=str(repo / "config" / "safety"),
            guardrails_file=str(repo / "config" / "guardrails" / "policy.en.yaml"),
            claims_file=str(repo / "config" / "response" / "claims.en.yaml"),
            messages_dir=str(repo / "config" / "conversation"),
            emergency_graph=world.emergency_graph or EMERGENCY_GRAPH,
            handoff_graph=world.handoff_graph or HANDOFF_GRAPH,
            phrase_with_model=False,
            placement=env.conversation.placement,
            covers=env.conversation.covers,
        ),
        events=EventSettings(
            sources_file=str(repo / "config" / "event_sources.yaml"),
            secrets={name: SecretStr(value) for name, value in tenant.secrets.items()},
        )
        if tenant
        else EventSettings(),
        models=models,
    )


def _prompts() -> str:
    """The reading and placement prompt versions in effect, for the report header
    (the behaviour has no switches)."""
    _, placement = instructions_for(jumps=True, paths=True)
    return f"{READING_PROMPT_VERSION}, {PLACEMENT_PROMPT_VERSION}/{placement}"


def _with_model(models: ModelSettings, model_id: str) -> ModelSettings:
    binding = models.binding.model_copy(update={"model_id": model_id})
    return models.model_copy(update={"binding": binding})


@dataclass(frozen=True, slots=True)
class _GraphSet:
    registry: GraphRegistry
    intent_graphs: Mapping[str, str]


class EngineOrchestrator:
    """`OrchestratorUnderTest` for the engine at this commit."""

    def __init__(
        self,
        *,
        repo: Path,
        graphs_root: Path,
        model_id: str | None = None,
        world: WorldSpec | None = None,
        model: bool = True,
    ) -> None:
        self._repo = repo
        self._model = model
        self._graphs_root = graphs_root
        self._world = world or WorldSpec()
        self._settings = eval_settings(repo, model_id, self._world, model=model)
        configure_logging(self._settings.logging)
        self._sets: dict[str, _GraphSet | Unavailable] = {}
        self._lock = asyncio.Lock()
        self._sessions = 0
        self.prompt_refs: set[str] = set()
        """Prompt refs of the orchestrator's own model calls, as recorded."""

    @property
    def model_configured(self) -> bool:
        return self._settings.models.google_api_key is not None

    @property
    def info(self) -> OrchestratorInfo:
        return OrchestratorInfo(
            name=f"engine (this commit), typed_consent {self._settings.conversation.typed_consent}"
            f"; prompts: {_prompts()}",
            model_id=self._settings.models.binding.model_id
            if self._model
            else "none (--no-model: empty readings)",
            prompt_ref=", ".join(sorted(self.prompt_refs)) or "none recorded",
        )

    async def open(
        self,
        graphs: str,
        *,
        fixture: str | None = None,
        channel: str | None = None,
        contact: str | None = None,
        key: str = "",
    ) -> "EngineSession | Unavailable":
        async with self._lock:
            loaded = self._sets.get(graphs)
            if loaded is None:
                loaded = self._load(graphs)
                self._sets[graphs] = loaded
            self._sessions += 1
            # A named run gets the same ids whichever run opened first (parallel runs).
            seed = zlib.crc32(key.encode()) if key else self._sessions
        if isinstance(loaded, Unavailable):
            return loaded
        name = fixture or self._world.default_fixture
        session = EngineSession(
            settings=self._settings,
            graphs=loaded,
            seed=seed,
            prompt_refs=self.prompt_refs,
            world=self._world.model_copy(
                update={
                    k: v for k, v in (("channel", channel), ("contact", contact)) if v is not None
                }
            ),
            mock_fixtures=self._world.fixtures.get(name, ()) if name else (),
            model=self._model,
        )
        try:
            await session.start()
        except BaseException:
            await session.aclose()
            raise
        return session

    def _load(self, name: str) -> _GraphSet | Unavailable:
        """Validate and register `common/` and the named sets (`base+sequencing`); activate
        every root graph."""
        hooks: list[GraphExtensionHook] = [install_fixture_tools]
        if self._world.connector is Connector.TENANT_MOCK:
            hooks = [
                install_fixture_tools_only,
                load_extension_hook(configured_provider().extension_hook),
            ]
        env = build_graph_validation_env(extension_hooks=hooks)
        registry = GraphRegistry()
        for directory in (self._world.common, *name.split(GRAPH_SETS)):
            reports = load_tree(registry, self._graphs_root / directory, env)
            broken = [report for report in reports if not report.is_valid]
            if broken:
                first = broken[0]
                rendered = first.errors[0].render() if first.errors else "invalid"
                detail = rendered.strip().splitlines()[-1].strip()
                where = Path(first.location).parent.name
                return Unavailable(
                    f"graph set {name!r} does not load on this engine "
                    f"({len(broken)} invalid; first: {where}: {detail})"
                )
        latest: dict[str, int] = {}
        intents: dict[str, str] = {}
        for graph in registry.roots():
            latest[graph.id] = max(latest.get(graph.id, 0), graph.version)
            for intent in graph.spec.intents or ():
                intents[intent.id] = graph.id
        for graph_id, version in latest.items():
            registry.activate(f"{graph_id}@{version}")
        return _GraphSet(registry=registry, intent_graphs=intents)


def load_tree(registry: GraphRegistry, root: Path, env: ValidationEnv) -> list[GraphReport]:
    """`GraphRegistry.load_dir` over every graph directory at any depth under `root` (a
    tenant's folders nest graphs as `<ticket>/<use case>/[<graph>/]graph.yaml`): validate
    them together, then register each valid graph whose subgraphs are valid or already
    registered."""
    directories = sorted(path.parent for path in root.rglob(GRAPH_FILE))
    reports = validate_many(directories, env)
    valid = {r.graph.ref: r.graph for r in reports if r.is_valid and r.graph is not None}
    changed = True
    while changed:
        changed = False
        for ref, graph in list(valid.items()):
            if any(s not in valid and s not in registry for s in graph.subgraph_refs()):
                del valid[ref]
                changed = True
    for graph in valid.values():
        registry.register(graph)
    return reports


TIMER_LINES_LIMIT = 200
"""Outbound turns read back around an `advance` (far more than a case sends)."""


@dataclass
class _ModelCalls:
    """Counts model round trips from the audit records (one record per agent run carries
    its own `model_calls`); the orchestrator's share is the calls outside any run."""

    prompt_refs: set[str]
    total: int = 0
    reading: int = 0
    consent: int = 0
    reading_input_tokens: int = 0

    async def record(self, record: ModelCallRecord) -> None:
        calls = record.response.get("model_calls", 1)
        count = calls if isinstance(calls, int) and calls > 0 else 1
        self.total += count
        if record.scope.traversal_id is None:
            self.reading += count
            self.reading_input_tokens += record.usage.input_tokens
            self.prompt_refs.add(record.scope.prompt_ref)
            if record.scope.prompt_ref == CONSENT_PROMPT_VERSION:
                self.consent += count


@dataclass
class EngineSession:
    settings: Settings
    graphs: _GraphSet
    seed: int
    prompt_refs: set[str]
    world: WorldSpec = field(default_factory=WorldSpec)
    mock_fixtures: tuple[MockFixtureSpec, ...] = ()
    model: bool = True
    clock: FrozenClock = field(default_factory=lambda: FrozenClock(START_AT))
    tools: EvalFixtureConnector = field(default_factory=EvalFixtureConnector)
    tracker: TraversalTracker = field(default_factory=TraversalTracker)
    _calls: _ModelCalls | None = None
    _engine: ConversationEngine | None = None
    _uow: UnitOfWorkFactory | None = None
    _closers: list[Any] = field(default_factory=list)
    _conversation: UUID | None = None
    _shown: list[ShownChoice] = field(default_factory=list)
    _seen: list[TraversalId] = field(default_factory=list)
    _messages: int = 0

    async def start(self) -> None:
        self._calls = _ModelCalls(prompt_refs=self.prompt_refs)
        container = build_container(
            self.settings,
            clock=self.clock,
            ids=seeded_id_generator(self.clock, seed=self.seed),
            persistence="memory",
            configure_logs=False,
            model_recorder=self._calls,
        )
        self._closers = [container.aclose]
        connectors: list[Any] = [self.tools]
        if self.world.connector is Connector.TENANT_MOCK:
            connectors.append(await self._tenant_mock(container))
        engine = build_conversation_engine(
            container,
            self.graphs.registry,
            connectors=connectors,
            owner="eval",
            outcome_observer=self.tracker,
            reader=None if self.model else EmptyReader(),
            consent_check=None if self.model else NoConsent(),
            choice_check=None if self.model else NoChoice(),
            line_phraser=None if self.model else ConfiguredLines(),
        )
        self._engine, self._uow = engine, container.uow_factory
        self._closers.append(engine.aclose)
        started = await engine.start_conversation(
            channel=self.world.channel, user_key=self._user_key()
        )
        self._conversation = started.conversation_id

    def _user_key(self) -> str:
        # Web chat keys a session, not a phone; the phone comes with each message.
        if self.world.channel.upper() == "WEB":
            return f"web-session-{self.world.contact}"
        return self.world.contact

    async def _tenant_mock(self, container: Any) -> Any:
        """The tenant's in-process mock on this world's clock, its webhooks posted to the
        engine's router, the named fixtures loaded; returns the connector on it."""
        engine_api = create_api_app([create_webhook_router(build_event_intake(container))])
        engine_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=engine_api), base_url=ENGINE_URL
        )
        mock = configured_provider().open_mock(
            clock=self.clock, engine_url=ENGINE_URL, engine_http=engine_http
        )
        self._closers += [engine_http.aclose, mock.aclose]
        if self.mock_fixtures:
            refused = await mock.world.load_fixtures(
                [InlineFixture(base=f.base, data=f.data) for f in self.mock_fixtures]
            )
            if refused is not None:
                raise SetupRefused(f"mock fixtures did not load: {refused.reason[:300]}")
        return mock.connector

    # --- the port --------------------------------------------------------------------------

    async def say(self, text: str) -> TurnObservation:
        return await self._send(text=text)

    async def tap(self, *, label: str | None = None, intent: str | None = None) -> TurnObservation:
        if intent is not None:
            return await self._send(button=intent_payload(intent))
        assert label is not None
        payload = resolve_button(label, shown=self._shown, pending=None)
        if isinstance(payload, ActionFailed):
            raise SetupRefused(payload.reason)
        return await self._send(button=payload)

    async def advance(self, delta: timedelta) -> tuple[str, ...]:
        """Lines sent while the clock moved: the outbound turns the timers' wakes wrote."""
        engine, uow = self._parts()
        before = await self._outbound_ids()
        self.clock.advance(delta)
        await settle(engine.runtime.sweepers, uow)
        self._note_seen()
        async with uow() as unit:
            assert self._conversation is not None
            recent = await unit.turns.recent(
                ConversationId(self._conversation), limit=TIMER_LINES_LIMIT
            )
        sent = [
            turn
            for turn in recent
            if turn.direction is TurnDirection.OUT and turn.turn_id not in before
        ]
        sent.sort(key=lambda turn: (turn.created_at, str(turn.turn_id)))
        return tuple(str(turn.content.get("text") or "") for turn in sent)

    async def _outbound_ids(self) -> set[TurnId]:
        _, uow = self._parts()
        assert self._conversation is not None
        async with uow() as unit:
            recent = await unit.turns.recent(
                ConversationId(self._conversation), limit=TIMER_LINES_LIMIT
            )
        return {turn.turn_id for turn in recent if turn.direction is TurnDirection.OUT}

    async def end_state(self) -> EndState:
        _, uow_factory = self._parts()
        runs = []
        async with uow_factory() as uow:
            for traversal_id in self._seen:
                traversal = await uow.traversals.get(traversal_id)
                if traversal is None:
                    continue
                root = traversal.frames[0] if traversal.frames else None
                ctx = {} if root is None else {k: _json(f.value) for k, f in root.ctx.items()}
                runs.append(
                    RunView(
                        graph=traversal.graph_id,
                        status=traversal.status.value,
                        outcome=traversal.outcome,
                        ctx=ctx,
                    )
                )
            calls = []
            for traversal_id in self._seen:
                calls.extend(await _all_tool_calls(uow, traversal_id))
        calls.sort(key=lambda call: (call.started_at, call.tool_call_id))
        return EndState(
            runs=tuple(runs),
            operation_calls=dict(self.tools.calls),
            tool_calls=tuple(
                ToolCallView(
                    call.operation,
                    {k: _json(v) for k, v in call.request.items()}
                    if isinstance(call.request, Mapping)
                    else {},
                )
                for call in calls
            ),
        )

    async def aclose(self) -> None:
        """Run every closer even when one fails; then raise the first failure."""
        closers, self._closers = list(reversed(self._closers)), []
        failure: Exception | None = None
        for close in closers:
            try:
                await close()
            except Exception as error:  # every closer must run; the first failure is raised
                failure = failure or error
        if failure is not None:
            raise failure

    # --- one message -----------------------------------------------------------------------

    async def _send(self, *, text: str | None = None, button: str | None = None) -> TurnObservation:
        engine, _ = self._parts()
        assert self._calls is not None
        self._messages += 1
        before_total, before_reading = self._calls.total, self._calls.reading
        before_consent, before_ops = self._calls.consent, Counter(self.tools.calls)
        before_tokens = self._calls.reading_input_tokens
        known = set(self.tracker.touched)
        started = time.perf_counter()
        reply = await engine.handle_turn(
            InboundMessage(
                channel=self.world.channel,
                user_key=self._user_key(),
                mobile=self.world.contact,
                channel_msg_id=f"eval-{self._messages}",
                text=text,
                button=button,
            )
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        if reply.queued or reply.duplicate:
            raise SetupRefused("the message was not handled at once (queued or duplicate)")
        self._shown = [
            ShownChoice(choice.label, choice.payload)
            for message in reply.messages
            for choice in message.choices
        ]
        self._note_seen()
        new = [t for t in self.tracker.touched if t not in known]
        understanding, state, pending = await self._stored(TurnId(reply.turn_id))
        asked = pending.question if pending is not None else None
        routing, raw = routing_of(understanding)
        target = understanding.get("target_graph") if understanding else None
        if not isinstance(target, str):
            target = await self._went_to(understanding)
        # The language read from this message only: the state's stored language defaults to
        # `en`, so falling back to it would pass a language check nothing detected.
        language = detected_language(understanding)
        return TurnObservation(
            routing=routing,
            raw=raw,
            went_to=target if isinstance(target, str) else None,
            started=tuple(await self._graphs_of(new)),
            asked=asked,
            model_calls=self._calls.total - before_total,
            reading_calls=self._calls.reading - before_reading,
            latency_ms=latency_ms,
            language=language,
            objectives=await self._objectives(state),
            replies=tuple(message.text for message in reply.messages),
            record=decision_record(understanding),
            consent_calls=self._calls.consent - before_consent,
            acknowledged=acknowledged(understanding),
            reading_input_tokens=self._calls.reading_input_tokens - before_tokens,
            operations=dict(Counter(self.tools.calls) - before_ops),
            sent=tuple(message.response_id or "" for message in reply.messages),
            menu=any(_offers_requests(message) for message in reply.messages),
            question_last=question_last(pending, reply.messages),
            lines=tuple(_maps((understanding or {}).get("lines"))),
        )

    async def _stored(
        self, turn_id: TurnId
    ) -> tuple[Mapping[str, JsonValue], Mapping[str, JsonValue], "Pending | None"]:
        _, uow_factory = self._parts()
        assert self._conversation is not None
        async with uow_factory() as uow:
            turn = await uow.turns.get(turn_id)
            record = await uow.conversation_states.load(ConversationId(self._conversation))
            state = record.state.model_dump(mode="json") if record is not None else {}
            asked = await self._asked(uow, state)
        understanding = dict(turn.understanding or {}) if turn is not None else {}
        return understanding, state, asked

    async def _asked(self, uow: Any, state: Mapping[str, JsonValue]) -> "Pending | None":
        """The question the customer now sees.

        - The conversation's own yes/no question (`state.asking`) is answered first.
        - Then the question of the active objective's run; a resume shows its
          question again without a new outcome.
        - Then, before the redesign, the run on top of the focus stack.
        - Otherwise the newest run, by its latest outcome, that is waiting for an answer,
          except the background objective's run: its question is held, not shown."""
        asking = state.get("asking")
        if isinstance(asking, Mapping) and isinstance(kind := asking.get("kind"), str):
            text = asking.get("text")
            return Pending(
                AskedQuestion(
                    graph=CONVERSATION_QUESTION,
                    node=kind.lower(),
                    options=tuple(choice.label for choice in self._shown),
                ),
                text=text if isinstance(text, str) else None,
                conversation=True,
            )
        objectives = state.get("objectives")
        active = objectives.get("active") if isinstance(objectives, Mapping) else None
        background = objectives.get("background") if isinstance(objectives, Mapping) else None
        focused = [
            TraversalId(UUID(ref))
            for frame in reversed(_maps(state.get("focus_stack")))
            if isinstance(ref := frame.get("traversal_id"), str)
        ]
        newest = list(reversed(self.tracker.touched))
        candidates: list[TraversalId] = []
        if isinstance(active, str):
            for traversal_id in newest:
                traversal = await uow.traversals.get(traversal_id)
                if traversal is not None and str(traversal.case_id) == active:
                    candidates.append(traversal_id)
        for traversal_id in dict.fromkeys([*candidates, *focused, *newest]):
            traversal = await uow.traversals.get(traversal_id)
            if (
                traversal is not None
                and traversal.status is TraversalStatus.AWAITING_INPUT
                and traversal.prompt is not None
                and (background is None or str(traversal.case_id) != background)
            ):
                question = traversal.prompt.question
                return Pending(
                    AskedQuestion(
                        graph=traversal.graph_id,
                        node=traversal.prompt.node_id,
                        options=tuple(option.label for option in question.options),
                        # The engine's offer of a value given earlier, or a question's own
                        # keep-or-change of a carried value (`when_known: confirm`).
                        keep_or_change=question.prompt.response_id == PLACED_RESPONSE
                        or traversal.prompt.state.get(PHASE) == CONFIRM_PHASE,
                    ),
                    response=question.prompt.response_id,
                    text=question.prompt.text,
                )
        return None

    async def _went_to(self, understanding: Mapping[str, JsonValue]) -> str | None:
        """After the redesign: the root graph of the run the plan's action names (a `Deliver`
        or `Resume` carries its `traversal_id`)."""
        plan = understanding.get("plan")
        action = plan.get("action") if isinstance(plan, Mapping) else None
        ref = action.get("traversal_id") if isinstance(action, Mapping) else None
        if not isinstance(ref, str):
            return None
        try:
            traversal_id = TraversalId(UUID(ref))
        except ValueError:
            return None
        graphs = await self._graphs_of([traversal_id])
        return graphs[0] if graphs else None

    async def _graphs_of(self, traversal_ids: Sequence[TraversalId]) -> list[str]:
        _, uow_factory = self._parts()
        graphs = []
        async with uow_factory() as uow:
            for traversal_id in traversal_ids:
                traversal = await uow.traversals.get(traversal_id)
                if traversal is not None:
                    graphs.append(traversal.graph_id)
        return graphs

    async def _objectives(self, state: Mapping[str, JsonValue]) -> ObjectivesView:
        objectives = state.get("objectives")
        if isinstance(objectives, Mapping):
            return await self._objectives_by_case(objectives)
        return objectives_of_focus(state)

    async def _objectives_by_case(self, objectives: Mapping[str, JsonValue]) -> ObjectivesView:
        """With objectives: case ids in the state; intent and details on the case rows."""
        _, uow_factory = self._parts()
        graphs: dict[str, str | None] = {}
        details: dict[str, Mapping[str, JsonValue]] = {}
        ids = [objectives.get("active"), *_list(objectives.get("paused"))]
        ids += [*_list(objectives.get("queued")), objectives.get("background")]
        async with uow_factory() as uow:
            for raw in ids:
                if not isinstance(raw, str):
                    continue
                case = await uow.cases.get(CaseId(UUID(raw)))
                intent = getattr(case, "intent", None)
                graph = self.graphs.intent_graphs.get(intent) if isinstance(intent, str) else None
                graphs[raw] = graph
                recorded = getattr(case, "details", None)
                if graph is not None and isinstance(recorded, Mapping):
                    details[graph] = dict(recorded)

        def graph_of(raw: JsonValue) -> str | None:
            return graphs.get(raw) if isinstance(raw, str) else None

        active = graph_of(objectives.get("active"))
        paused = [g for g in map(graph_of, _list(objectives.get("paused"))) if g]
        queued = [g for g in map(graph_of, _list(objectives.get("queued"))) if g]
        return ObjectivesView(
            active=active,
            paused=tuple(paused),
            queued=tuple(queued),
            details=details,
            background=graph_of(objectives.get("background")),
        )

    def _note_seen(self) -> None:
        for traversal_id in self.tracker.touched:
            if traversal_id not in self._seen:
                self._seen.append(traversal_id)

    def _parts(self) -> tuple[ConversationEngine, UnitOfWorkFactory]:
        if self._engine is None or self._uow is None:
            raise RuntimeError("the eval session was not started")
        return self._engine, self._uow


# --- reading the stored records (the one place that knows their shapes) ----------------------


@dataclass(frozen=True, slots=True)
class Pending:
    """The question the customer now sees, with what finds it among the messages sent."""

    question: AskedQuestion
    response: str | None = None
    """The run question's response id."""
    text: str | None = None
    """Its text as asked (the conversation's own question: as worded, None if configured)."""
    conversation: bool = False
    """The conversation's own yes/no question."""


def question_last(pending: Pending | None, messages: Sequence[OutboundMessage]) -> bool | None:
    """Whether the pending question is the last message sent (None: no question pending).
    The last message carries it when it came from the question's response, contains the
    question as asked, or (the conversation's own question) offers its yes and no."""
    if pending is None:
        return None
    if not messages:
        return False
    last = messages[-1]
    if pending.response is not None and last.response_id == pending.response:
        return True
    if pending.text and pending.text.strip().casefold() in last.text.casefold():
        return True
    return pending.conversation and any(
        _payload_kind(choice.payload) in {PayloadKind.CONTINUE, PayloadKind.LEAVE}
        for choice in last.choices
    )


def _offers_requests(message: OutboundMessage) -> bool:
    """A menu: the message offers requests to start (intent buttons)."""
    return any(_payload_kind(choice.payload) is PayloadKind.INTENT for choice in message.choices)


def _payload_kind(payload: str) -> PayloadKind | None:
    decoded = ConversationPayload.decode(payload)
    return decoded.kind if decoded is not None else None


_LEGACY_ACTS: Mapping[str, Routing] = {
    "ANSWER": Routing.ANSWER,
    "CORRECTION": Routing.ANSWER,
    "NEW_INTENT": Routing.START,
    "RESUME": Routing.RESUME,
    "CANCEL": Routing.STOP,
    "DECLINE": Routing.STOP,
    "HUMAN_REQUEST": Routing.HUMAN,
    "HAZARD": Routing.SAFETY,
    "SMALL_TALK": Routing.CHAT,
    "UNCLEAR": Routing.CLARIFY,
    "MENU": Routing.CLARIFY,
    "OFFER": Routing.CLARIFY,
    "REASK": Routing.REASK,
    "AGENT": Routing.AGENT,
}
"""`BindingRecord.act` (`binder.dispatched_act`) → routing."""

_PLAN_ACTIONS: Mapping[str, Routing] = {
    "StartEmergency": Routing.SAFETY,
    "PostToAgent": Routing.AGENT,
    "Deliver": Routing.ANSWER,
    "PersonUnavailable": Routing.HUMAN_DECLINED,
    "Help": Routing.HELP,
    "CannotHelp": Routing.CANNOT_HELP,
    "Decline": Routing.CANNOT_HELP,
    "PassHumanRequest": Routing.HUMAN,
    "StartVoiceHandoff": Routing.HUMAN,
    "Jump": Routing.ANSWER,
    "Cancel": Routing.STOP,
    "Close": Routing.STOP,
    "RefuseCancel": Routing.STOP,
    "Resume": Routing.RESUME,
    "Start": Routing.START,
    "PauseAndStart": Routing.START,
    "Replace": Routing.START,
    "Retry": Routing.START,
    "StartObjective": Routing.START,
    "ConfirmRepeat": Routing.CONFIRM_REPEAT,
    "AskMissing": Routing.ASK_MISSING,
    "Clarify": Routing.CLARIFY,
    "Menu": Routing.CLARIFY,
}
"""`TurnUnderstanding.plan.action.kind` (`engine.conversation.plan.Action`) → routing. The
action says what the turn did whichever rule chose it: the same rule id can start, resume or
re-ask (`answer` and `form.answer` also answer the conversation's own yes/no question;
`changes`, `form.intent`, `form.topic` take a request rule's action)."""

_REASK_RULES: Mapping[str, Routing] = {
    "control.repeat": Routing.REPEAT,
    "control.help": Routing.HELP,
    "control.stop": Routing.STOP,
    "control.human_unavailable": Routing.HUMAN_DECLINED,
    "changes": Routing.CHANGE,
    "request.after": Routing.QUEUED,
    "request.retry": Routing.QUEUED,
}
"""A `Reask` shows the pending question again; the rule says why. Any other rule's re-ask
(`answer.*`, `form.stale_button`, `model_down`, `empty`, ...) is `REASK`."""

_ASKING_RULES = frozenset({"answer", "form.answer", "answer.same_request", "control.stop"})
"""Rules that answer the conversation's own yes/no question (`answer.same_request`: the same
request, alone or beside a yes/no); a "no" that takes the objective off the agenda
(`DropObjective`) stopped it. `asking.by_button` (R5l) is a plain re-ask (`REASK`)."""


async def _all_tool_calls(uow: Any, traversal_id: TraversalId) -> list[Any]:
    calls: list[Any] = []
    after = None
    while True:
        page = await uow.tool_calls.list_for_traversal(traversal_id, limit=200, after=after)
        calls.extend(page.items)
        if page.next_cursor is None:
            return calls
        after = page.next_cursor


def routing_of(understanding: Mapping[str, JsonValue] | None) -> tuple[Routing, str]:
    """The stored turn record → (routing, a short raw description for the report)."""
    if not understanding:
        return Routing.OTHER, "no understanding stored"
    plan = understanding.get("plan")
    if understanding.get("version") == 2 and isinstance(plan, Mapping):
        rule = plan.get("rule")
        action = plan.get("action")
        name = _action_name(action)
        raw = f"{understanding.get('source')}:{rule}/{name}"
        if name is not None and name in _PLAN_ACTIONS:
            return _PLAN_ACTIONS[name], raw
        if name != "Reask":
            return Routing.OTHER, raw
        if isinstance(action, Mapping) and action.get("noted") is True:
            return Routing.QUEUED, raw
        if rule in _ASKING_RULES and _drops_objective(plan.get("records")):
            return Routing.STOP, raw
        return (
            _REASK_RULES.get(rule, Routing.REASK) if isinstance(rule, str) else Routing.REASK
        ), raw
    act = understanding.get("act")
    raw = f"{understanding.get('layer')}:{act}/{understanding.get('policy_rule')}"
    if understanding.get("policy_rule") == "owner_agent":
        return Routing.AGENT, raw
    return (_LEGACY_ACTS.get(act, Routing.OTHER) if isinstance(act, str) else Routing.OTHER), raw


_RECORD_KEYS = (
    "source",
    "form",
    "reading",
    "attempts",
    "screen",
    "plan",
    "consent",
    "start_inputs",
    "lines",
    "placement",
    "lane_placement",
    "failure",
    "act",
    "layer",
    "policy_rule",
    "proposed",
)
"""What a failing run keeps of the stored turn record: how the message was read and what was
decided (v2 `TurnUnderstanding`, or a legacy `BindingRecord`), not reply ids."""


def acknowledged(understanding: Mapping[str, JsonValue] | None) -> str:
    """The source of the start line in the stored turn record, else `none`."""
    for record in _list((understanding or {}).get("lines")):
        if isinstance(record, Mapping) and record.get("kind") == "start":
            source = record.get("source")
            return source if isinstance(source, str) else "none"
    return "none"


def decision_record(understanding: Mapping[str, JsonValue] | None) -> dict[str, JsonValue]:
    """The parts of the stored turn record that explain the routing."""
    if not understanding:
        return {}
    return {
        key: understanding[key]
        for key in _RECORD_KEYS
        if key in understanding and understanding[key] not in (None, "", [], {})
    }


def _drops_objective(records: JsonValue) -> bool:
    return any(_action_name(record) == "DropObjective" for record in _list(records))


def detected_language(understanding: Mapping[str, JsonValue] | None) -> str | None:
    """The language the model read from the message (`proposed.language` of a
    `BindingRecord`, `reading.language` of a `TurnUnderstanding`); None for form matches."""
    if not understanding:
        return None
    for holder in ("reading", "proposed"):
        part = understanding.get(holder)
        if isinstance(part, Mapping):
            language = part.get("language")
            if isinstance(language, str) and language:
                return language
    return None


def _action_name(action: JsonValue) -> str | None:
    if isinstance(action, str):
        return action
    if isinstance(action, Mapping):
        for key in ("kind", "type", "action"):
            value = action.get(key)
            if isinstance(value, str):
                return value
    return None


def objectives_of_focus(state: Mapping[str, JsonValue]) -> ObjectivesView:
    """Without objectives: the focus stack (top last) is the active and the paused runs; the
    deferred intents wait their turn."""
    framed = [_graph_id(frame.get("graph")) for frame in _maps(state.get("focus_stack"))]
    stack = [graph for graph in framed if graph]
    deferred = [_graph_id(item.get("graph")) for item in _maps(state.get("deferred_intents"))]
    return ObjectivesView(
        active=stack[-1] if stack else None,
        paused=tuple(stack[:-1]),
        queued=tuple(graph for graph in deferred if graph),
    )


def _graph_id(ref: JsonValue) -> str | None:
    return ref.split("@", 1)[0] if isinstance(ref, str) else None


def _maps(value: JsonValue) -> list[Mapping[str, JsonValue]]:
    return [item for item in _list(value) if isinstance(item, Mapping)]


def _list(value: JsonValue) -> list[JsonValue]:
    return list(value) if isinstance(value, list) else []


def _json(value: object) -> JsonValue:
    """A context value as plain JSON for checks and reports."""
    match value:
        case Unknown():
            return None
        case bool() | int() | float() | str() | None:
            return value
        case Decimal():
            return float(value)
        case datetime() | date():
            return value.isoformat()
        case timedelta():
            return value.total_seconds()
        case list():
            return [_json(item) for item in value]
        case dict():
            return {str(k): _json(v) for k, v in value.items()}
    return str(value)
