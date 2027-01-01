"""Assembles the conversation layer from ports (called by `engine.bootstrap` only).

Two steps because the runtime and the conversation layer need each other: `prepare` builds
what the runtime needs from the conversation layer (the background `OutcomeListener` and the
`conversation` variable source), bootstrap builds the runtime with them, then `connect` builds
the use cases on top of that runtime.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

from engine.conversation.choice_check import ChoiceCheck, ModelChoiceCheck
from engine.conversation.consent import ConsentCheck, ModelConsentCheck, TypedConsent
from engine.conversation.customer_context import (
    CustomerContexts,
    CustomerContextSource,
    NoCustomerContext,
)
from engine.conversation.dispatch import Dispatcher, SpecialGraphs
from engine.conversation.followup import FollowUp
from engine.conversation.given_offer import GivenOffer
from engine.conversation.given_values import VisitLogGivenValues
from engine.conversation.greeting import Greetings
from engine.conversation.guardrails import LiveGuardrails, load_guardrails
from engine.conversation.human import HumanThread
from engine.conversation.line_phraser import ModelLinePhraser
from engine.conversation.lines import LinePhraser, internal_names
from engine.conversation.listener import ConversationOutcomeListener
from engine.conversation.manager import CoverSource, HandleTurn, PlacementStep, SpecialIntents
from engine.conversation.message_phraser import ConversationMessagePhraser
from engine.conversation.messages import load_messages
from engine.conversation.objectives import ObjectiveBook
from engine.conversation.opening import StartConversation
from engine.conversation.placement import MapShape, ModelPlacer, Placer, WorkflowMaps
from engine.conversation.reader import Reader, ReadingBudget, TurnReader
from engine.conversation.reading_input import ExampleBudget
from engine.conversation.replies import Replies
from engine.conversation.rules import Thresholds
from engine.conversation.safety import load_safety_screen
from engine.conversation.sentiment import load_sentiment
from engine.conversation.session import ConversationSession
from engine.conversation.start_inputs import DeclaredStartInputs, StartInputs
from engine.conversation.turn_gateway import GatewaySettings, TurnGateway
from engine.conversation.value_reading import ModelValueReader, ValueReader
from engine.conversation.wake_context import ConversationValues
from engine.domain.clock import Clock
from engine.domain.ids import IdGenerator
from engine.graph.analysis.question_map import LabelRenderer
from engine.graph.compiled import CompiledResponse
from engine.graph.registry import GraphRegistry
from engine.graph.vocabulary import InMemoryVocabulary, Vocabulary
from engine.models.port import AgentRunner, ModelClient
from engine.models.tiers import ModelChain
from engine.observability.tracing import Tracer
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.claims import load_claim_rules
from engine.response.composer import Composer, Phraser
from engine.response.outbox import ReplyWriter
from engine.response.templates import SandboxTemplateRenderer
from engine.response.validator import ResponseValidator
from engine.routing.catalog import ActiveCatalog
from engine.routing.router import Router
from engine.runtime.port import GraphRuntime
from engine.settings import ConversationSettings
from engine.tools.gateway import ToolGateway
from engine.tools.sdk import InboundSessionBinding


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationPorts:
    settings: ConversationSettings
    tenant_id: str
    uow_factory: UnitOfWorkFactory
    clock: Clock
    ids: IdGenerator
    graphs: GraphRegistry
    model_client: ModelClient
    agent_runner: AgentRunner
    reading_chain: ModelChain
    """The reading's models in order: `models.binding`, then the fallbacks."""
    reading_budget: ReadingBudget
    human: HumanThread
    owner: str
    """Lease owner name of this process's conversation worker."""
    tool_gateway: ToolGateway
    greeting_identity_operation: str | None = None
    inbound_session_binding: InboundSessionBinding | None = None
    tracer: Tracer | None = None
    second_reading: tuple[ModelChain, ReadingBudget] | None = None
    """The deeper reading's model and budget: read once more before the rules say
    we are already on what the customer asked. Production always sets it."""
    customer_context_source: CustomerContextSource = field(default_factory=NoCustomerContext)
    vocabulary: Vocabulary = field(default_factory=InMemoryVocabulary)
    """The tenant's start-input names: the catalog's `accepts` and the fill."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationUseCases:
    handle_turn: HandleTurn
    start_conversation: StartConversation
    router: Router


class ConversationAssembly:
    def __init__(
        self, ports: ConversationPorts, *, line_phraser: LinePhraser | None = None
    ) -> None:
        """`line_phraser` replaces the production `ModelLinePhraser` (tests and
        scenarios: `ConfiguredLines`); the turn path and the background listener share it."""
        self._ports = ports
        settings = ports.settings
        self.line_phraser: LinePhraser = line_phraser or ModelLinePhraser(
            ports.agent_runner,
            chain=ports.reading_chain,
            clock=ports.clock,
            validator=ResponseValidator(load_claim_rules(Path(settings.claims_file))),
            primary_attempt_s=settings.lines.primary_attempt_s,
        )
        self.customer_contexts = CustomerContexts(
            settings.customer_context, ports.customer_context_source, ports.clock
        )
        # Routing offers the active root versions and follows each reload.
        self.router = Router(
            ActiveCatalog(ports.graphs, language=settings.language, vocabulary=ports.vocabulary)
        )
        self.replies = Replies(load_messages(Path(settings.messages_dir), settings.language))
        self.greetings = Greetings(
            clock=ports.clock,
            text=self.replies.text,
            identity_operation=ports.greeting_identity_operation,
            gateway=ports.tool_gateway,
            tracer=ports.tracer,
        )
        policy = load_guardrails(Path(settings.guardrails_file))
        self.guardrails = LiveGuardrails(policy)
        self.writer = ReplyWriter(
            clock=ports.clock,
            ids=ports.ids,
            tenant_id=ports.tenant_id,
            first_reply_prefix=self.greetings.prefix_for,
            clean=policy.clean,
        )
        self.listener = ConversationOutcomeListener(
            composer=Composer(phraser=None),
            replies=self.replies,
            writer=self.writer,
            graphs=ports.graphs,
            router=self.router,
            tenant_id=ports.tenant_id,
            clock=ports.clock,
            lines=self.line_phraser,
            internal=self._internal_names(),
            lines_timeout_s=settings.lines.timeout_s,
        )
        self.context = ConversationValues()
        self.sentiment = load_sentiment(Path(settings.sentiment_file))
        self.phraser = self._build_phraser()
        self.message_phraser = (
            ConversationMessagePhraser(
                phraser=self.phraser,
                uow_factory=ports.uow_factory,
                tenant_id=ports.tenant_id,
                sentiment=self.sentiment,
            )
            if self.phraser is not None
            else None
        )

    def _internal_names(self) -> Callable[[], frozenset[str]]:
        """Names the customer must never see, kept per graph generation."""
        graphs = self._ports.graphs
        cache: dict[int, frozenset[str]] = {}

        def names() -> frozenset[str]:
            generation = graphs.generation
            if generation not in cache:
                cache.clear()
                cache[generation] = internal_names(graphs, self.router.catalog.entries())
            return cache[generation]

        return names

    def _build_phraser(self) -> Phraser | None:
        settings = self._ports.settings
        if not settings.phrase_with_model:
            return None
        return Phraser(
            self._ports.model_client,
            ResponseValidator(load_claim_rules(Path(settings.claims_file))),
        )

    def _label(self) -> LabelRenderer:
        renderer = SandboxTemplateRenderer()
        language = self._ports.settings.language

        def label(response: CompiledResponse, choice: str) -> str | None:
            rendered = renderer.render(
                response, {"item": choice}, language=language, channel="default"
            )
            return rendered if isinstance(rendered, str) else None

        return label

    def _covers(self) -> CoverSource:
        """What each intent's workflow covers, always listed."""
        settings = self._ports.settings.covers
        maps = WorkflowMaps(self._ports.graphs, label=self._label())
        common: list[frozenset[str]] = []

        def shared() -> frozenset[str]:
            """Part titles reached by two or more catalog workflows (sign-in, feedback): they
            tell no request apart, so they are not listed."""
            if not common:
                counts: dict[str, int] = {}
                for ref in {e.graph for e in self.router.catalog.entries()}:
                    found = maps.of(ref)
                    for part in set(found.parts if found is not None else ()):
                        counts[part] = counts.get(part, 0) + 1
                common.append(frozenset(p for p, n in counts.items() if n > 1))
            return common[0]

        def covers(ref: str) -> tuple[str, ...]:
            found = maps.of(ref)
            if found is None:
                return ()
            return found.covers(settings.max_labels, common=shared())

        return covers

    def _placement(
        self, placer: Placer | None, runtime: GraphRuntime, values: ValueReader | None = None
    ) -> PlacementStep:
        """The placement reading with jumps, always on."""
        ports, settings = self._ports, self._ports.settings.placement
        label = self._label()
        maps = WorkflowMaps(ports.graphs, label=label)
        return PlacementStep(
            placer=placer
            or ModelPlacer(
                ports.agent_runner,
                chain=tuple(
                    replace(model, thinking_level=settings.thinking_level)
                    for model in ports.reading_chain
                ),
                clock=ports.clock,
            ),
            maps=maps,
            shape=MapShape(
                brief=settings.brief,
                brief_prompt_chars=settings.brief_prompt_chars,
                max_questions=settings.max_questions,
            ),
            start_timeout_s=settings.start_timeout_s,
            unfit_timeout_s=settings.timeout_s,
            menus=runtime.menus,
            values=values
            or ModelValueReader(ports.agent_runner, chain=ports.reading_chain, clock=ports.clock),
            given=VisitLogGivenValues(ports.uow_factory, maps.of),
        )

    def _second_reader(self, reader: Reader | None) -> Reader | None:
        ports = self._ports
        if reader is not None or ports.second_reading is None:
            return None
        chain, budget = ports.second_reading
        return TurnReader(
            ports.agent_runner,
            chain=chain,
            budget=budget,
            clock=ports.clock,
            sentiment=self.sentiment,
        )

    def connect(
        self,
        runtime: GraphRuntime,
        *,
        reader: Reader | None = None,
        start_inputs: StartInputs | None = None,
        consent_check: ConsentCheck | None = None,
        placer: Placer | None = None,
        value_reader: ValueReader | None = None,
        choice_check: ChoiceCheck | None = None,
        second_reader: Reader | None = None,
    ) -> ConversationUseCases:
        """The use cases on `runtime`; `reader` replaces the production `TurnReader` (tests
        read with constructed readings, never a fake model), and
        `start_inputs` the production `DeclaredStartInputs`, and `consent_check`
        the production `ModelConsentCheck` (tests check with constructed verdicts), and `placer`
        the production `ModelPlacer`, and `value_reader` the production `ModelValueReader`,
        and `choice_check` the production `ModelChoiceCheck`. The deeper
        reading is the production `TurnReader` on `ports.second_reading` when
        `reader` is not replaced; with a replaced `reader` only an explicit `second_reader`
        reads again (tests opt in, so a scripted reading is never consumed twice)."""
        ports, settings = self._ports, self._ports.settings
        placement = self._placement(placer, runtime, value_reader)
        # The listener's hand-over keeps values given earlier for the
        # request brought forward, within the line limit (an exception to "no model calls in a
        # checkpoint").
        self.listener.connect_offer(
            GivenOffer(
                given=placement.given,
                placer=placement.placer,
                maps=placement.maps.of,
                tenant_id=ports.tenant_id,
                timeout_s=settings.lines.timeout_s,
            ),
            max_age=timedelta(seconds=settings.placement.max_age_s),
        )
        followup = FollowUp(
            composer=Composer(phraser=self.phraser),
            replies=self.replies,
            router=self.router,
            graphs=ports.graphs,
            uow_factory=ports.uow_factory,
            tenant_id=ports.tenant_id,
            clock=ports.clock,
        )
        objectives = ObjectiveBook(
            uow_factory=ports.uow_factory,
            runtime=runtime,
            clock=ports.clock,
            ids=ports.ids,
            tenant_id=ports.tenant_id,
            repeat_window=timedelta(seconds=settings.repeat_window_s),
            maps=placement.maps.of,
        )
        session = ConversationSession(
            uow_factory=ports.uow_factory,
            clock=ports.clock,
            graphs=ports.graphs,
            router=self.router,
            replies=self.replies,
            writer=self.writer,
            customer_contexts=self.customer_contexts,
            human=ports.human,
            objectives=objectives,
            tenant_id=ports.tenant_id,
            owner=ports.owner,
            confirmation_idle=timedelta(seconds=settings.confirmation_idle_s),
            recent_window=timedelta(seconds=settings.repeat_window_s),
        )
        dispatcher = Dispatcher(
            runtime=runtime,
            router=self.router,
            replies=self.replies,
            followup=followup,
            objectives=objectives,
            start_inputs=start_inputs
            or DeclaredStartInputs(
                uow_factory=ports.uow_factory,
                graphs=ports.graphs,
                objectives=objectives,
                vocabulary=ports.vocabulary,
            ),
            clock=ports.clock,
            special=SpecialGraphs(
                emergency=settings.emergency_graph,
                handoff=settings.handoff_graph,
                voice_handoff=settings.voice_handoff_graph,
            ),
            lead=session,
            tenant_id=ports.tenant_id,
            lines=self.line_phraser,
            internal=self._internal_names(),
            lines_timeout_s=settings.lines.timeout_s,
            placed_max_age=timedelta(seconds=settings.placement.max_age_s),
            tracer=ports.tracer,
        )
        gateway = TurnGateway(
            uow_factory=ports.uow_factory,
            clock=ports.clock,
            ids=ports.ids,
            settings=GatewaySettings(
                tenant_id=ports.tenant_id,
                lease_ttl=timedelta(seconds=settings.lease_ttl_s),
                coalesce_window=timedelta(seconds=settings.coalesce_window_s),
            ),
        )
        resolved_reader = reader or TurnReader(
            ports.agent_runner,
            chain=ports.reading_chain,
            budget=ports.reading_budget,
            clock=ports.clock,
            sentiment=self.sentiment,
        )
        handle = HandleTurn(
            gateway=gateway,
            session=session,
            reader=resolved_reader,
            screen=load_safety_screen(Path(settings.safety_dir)),
            objectives=objectives,
            dispatcher=dispatcher,
            greetings=self.greetings,
            router=self.router,
            graphs=ports.graphs,
            special=SpecialIntents(
                emergency_graph_id=settings.emergency_graph.split("@", 1)[0],
                handoff_graph_id=settings.handoff_graph.split("@", 1)[0],
                voice_handoff_graph_id=(
                    settings.voice_handoff_graph.split("@", 1)[0]
                    if settings.voice_handoff_graph
                    else None
                ),
                voice_handoff_routes=settings.voice_handoff_routes,
            ),
            thresholds=Thresholds(
                route=settings.route_threshold,
                clarify=settings.clarify_threshold,
                max_unclear_turns=settings.max_unclear_turns,
                max_unfit_answers=settings.max_unfit_answers,
            ),
            clock=ports.clock,
            owner=ports.owner,
            consent_check=consent_check
            or ModelConsentCheck(
                ports.agent_runner,
                chain=ports.reading_chain,
                budget=ports.reading_budget,
                clock=ports.clock,
            ),
            typed_consent=TypedConsent(settings.typed_consent),
            second_reader=second_reader or self._second_reader(reader),
            choice_check=choice_check
            or ModelChoiceCheck(
                ports.agent_runner,
                chain=ports.reading_chain,
                budget=ports.reading_budget,
                clock=ports.clock,
            ),
            tracer=ports.tracer,
            inbound_session_binding=ports.inbound_session_binding,
            examples=ExampleBudget(
                per_intent=settings.reading_examples_per_intent,
                total=settings.reading_examples_total,
            ),
            placement=placement,
            covers=self._covers(),
            sentiment=self.sentiment,
            guardrails=self.guardrails,
        )
        start = StartConversation(
            gateway=gateway,
            session=session,
            replies=self.replies,
            greetings=self.greetings,
            owner=ports.owner,
            tracer=ports.tracer,
        )
        return ConversationUseCases(
            handle_turn=handle, start_conversation=start, router=self.router
        )
