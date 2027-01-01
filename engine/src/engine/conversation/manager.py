"""`HandleTurn`: the conversation manager's use case.

accept (dedupe) → lease → for each pending batch: form match → load (state, objectives, the
agenda's runs) → read (one structured model call per typed message, within the model chain's
budget; the word screen only when no model answered) → rules (`decide`, pure) → store the plan
(`record_plan`) → dispatch (the runtime) → one unit of work saving the conversation state
(CAS), the outbound turns, the outbox rows and the turn record → release the lease. A batch
redelivered after its plan was stored runs the stored plan without reading again.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from time import monotonic
from typing import Literal
from uuid import UUID

from engine.conversation.choice_check import CheckedChoice, ChoiceCheck, ChoiceRequest
from engine.conversation.consent import Checked, ConsentCheck, ConsentRequest, TypedConsent
from engine.conversation.dispatch import Dispatcher, DispatchScope, HeldOffer, TurnProgress
from engine.conversation.form_match import (
    FormKind,
    FormMatch,
    PendingQuestion,
    match_form,
    typed_text,
)
from engine.conversation.given_offer import GivenOffer, OfferScope
from engine.conversation.given_values import GivenValue, GivenValues, NoGivenValues
from engine.conversation.greeting import Greetings, allows_welcome
from engine.conversation.guardrails import GuardrailPolicy, LiveGuardrails
from engine.conversation.objectives import Objective, Objectives, RepeatMatch
from engine.conversation.placement import (
    KeptAnswer,
    MapShape,
    Placed,
    PlacementRecord,
    PlacementRequest,
    Placer,
    WorkflowMaps,
    checked,
    checked_reuse,
    shaped,
    with_menus,
)
from engine.conversation.plan import (
    GIVEN_RULE,
    JUMP_RULE,
    NOT_CHOSEN_RULE,
    TO_VERIFY_RULE,
    UNVERIFIED_RULE,
    VERIFIED_RULE,
    Cancel,
    CannotHelp,
    Clarify,
    Deliver,
    Jump,
    PauseAndStart,
    Plan,
    PostToAgent,
    PostToTeam,
    Reask,
    RecordObjective,
    Replace,
    Resume,
    Retry,
    Start,
    StartObjective,
)
from engine.conversation.reader import Read, Reader, ReadingRequest, Unread
from engine.conversation.reading import Reading
from engine.conversation.reading_input import (
    CONVERSATION,
    CustomerSummary,
    ExampleBudget,
    ObjectiveLine,
    QuestionLine,
    ReadingInput,
)
from engine.conversation.rules import (
    ActiveRun,
    HandedOff,
    RuleInput,
    Thresholds,
    continues,
    decide,
    reads_again,
)
from engine.conversation.safety import SafetyScreen
from engine.conversation.sentiment import Sentiment, counted
from engine.conversation.session import ConversationSession, TurnContext
from engine.conversation.turn_gateway import (
    Accepted,
    InboundMessage,
    TurnGateway,
    batch_button,
    batch_text,
    inbound_session_id,
    voice_call_id,
    voice_language_request,
)
from engine.conversation.understanding import (
    AttemptRecord,
    ChoiceRecord,
    ConsentRecord,
    Source,
    TurnUnderstanding,
    parse_understanding,
)
from engine.conversation.value_reading import (
    ValueReader,
    ValueRequest,
    ValuesRead,
    candidates,
    decided,
    value_inputs,
)
from engine.conversation.views import OpenTraversal, with_person, with_team
from engine.domain.clock import Clock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ConversationOwner, ConversationStateRecord, TurnRecord
from engine.domain.language import supported_language
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.graph.analysis.confirmation import confirmation_gates_write
from engine.graph.analysis.option_reply import option_leads_to_reply
from engine.graph.compiled import CompiledGraph
from engine.graph.registry import GraphRegistry
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.graph.spec.nodes.subgraph import SubgraphSpec
from engine.models.port import ModelNotConfigured
from engine.observability.logging import get_logger
from engine.observability.trace_ids import trace_scope
from engine.observability.tracing import NoOpTracer, SpanHandle, SpanKind, SpanSpec, Tracer
from engine.persistence.ports.errors import LeaseLost
from engine.response.composer_types import OutboundMessage
from engine.routing.catalog import IntentEntry
from engine.routing.router import Router, is_eligible
from engine.runtime.jumps import VisitedMenu
from engine.tools.sdk import InboundSessionBinding, InboundSessionBindingResult

log = get_logger(__name__)

DEFAULT_HAZARD_DEFINITION = "Danger to people or property happening now."
CONFIRM = "CONFIRM"
INBOUND_SESSION_TIMEOUT_S = 0.4


class InboundSessionConflict(RuntimeError):
    """The channel sender does not own the verified session bound to this conversation."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnReply:
    """What handling one inbound message produced. The same messages are in the outbox."""

    conversation_id: UUID
    turn_id: UUID
    messages: tuple[OutboundMessage, ...] = ()
    understanding: TurnUnderstanding | None = None
    duplicate: bool = False
    """The message was delivered before; `messages` are the replies sent then."""
    queued: bool = False
    """Another worker holds the conversation lease and will handle the turn."""


type MenuSource = Callable[[TraversalId], Awaitable[tuple[VisitedMenu, ...]]]

type CoverSource = Callable[[str], tuple[str, ...]]
"""What the workflow of a root graph (`id@version`) covers."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PlacementStep:
    """The placement reading, with jumps, value reading,
    option paths, one quote per menu and placing ahead, always
    on; not switches."""

    placer: Placer
    maps: WorkflowMaps
    shape: MapShape = field(default_factory=MapShape)
    start_timeout_s: float = 8.0
    """The model's limit when the message starts a workflow."""
    unfit_timeout_s: float = 8.0
    """The limit for typed text that does not fit the pending question."""
    menus: MenuSource
    """The menus the active run asked before, so the reading may pick another
    option of one and the run moves back to it."""
    values: ValueReader
    """A start also reads, in parallel with placement, the values
    the workflow takes from the message (`value_reading`)."""
    given: GivenValues = field(default_factory=NoGivenValues)
    """Values the customer gave earlier in the conversation, offered on every
    start (typed or tapped) to a question that asks for the same thing, keep-or-change; and on every
    return to a run's pending question (`given_offer`)."""


@dataclass(slots=True)
class _Phases:
    """Milliseconds a drain spent per phase, summed over its batches, for the turn span."""

    ms: dict[str, float] = field(default_factory=dict)

    @contextmanager
    def timed(self, phase: str) -> Iterator[None]:
        started = monotonic()
        try:
            yield
        finally:
            self.ms[phase] = self.ms.get(phase, 0.0) + (monotonic() - started) * 1000

    def metadata(self) -> dict[str, str | int | float | bool | None]:
        return {f"phase.{phase}_ms": round(spent) for phase, spent in self.ms.items()}


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecialIntents:
    """Graphs routed by explicit controls and kept out of the regular intent catalog."""

    emergency_graph_id: str
    handoff_graph_id: str
    voice_handoff_graph_id: str | None = None
    voice_handoff_routes: Mapping[str, str] = field(default_factory=dict)


class HandleTurn:
    def __init__(
        self,
        *,
        gateway: TurnGateway,
        session: ConversationSession,
        reader: Reader,
        screen: SafetyScreen,
        objectives: Objectives,
        dispatcher: Dispatcher,
        greetings: Greetings,
        router: Router,
        graphs: GraphRegistry,
        special: SpecialIntents,
        thresholds: Thresholds,
        clock: Clock,
        owner: str,
        consent_check: ConsentCheck,
        typed_consent: TypedConsent,
        choice_check: ChoiceCheck | None = None,
        second_reader: Reader | None = None,
        tracer: Tracer | None = None,
        examples: ExampleBudget | None = None,
        placement: PlacementStep | None = None,
        covers: CoverSource | None = None,
        inbound_session_binding: InboundSessionBinding | None = None,
        guardrails: LiveGuardrails | None = None,
        sentiment: Sentiment | None = None,
    ) -> None:
        self._guardrails = guardrails
        self._sentiment = sentiment or Sentiment()
        self._placement = placement
        self._offer = (
            GivenOffer(
                given=placement.given,
                placer=placement.placer,
                maps=placement.maps.of,
                tenant_id=session.tenant_id,
                timeout_s=placement.start_timeout_s,
            )
            if placement is not None
            else None
        )
        self._covers = covers
        self._examples = examples if examples is not None else ExampleBudget()
        self._clock = clock
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._gateway = gateway
        self._session = session
        self._reader = reader
        self._second_reader = second_reader
        self._screen = screen
        self._objectives = objectives
        self._dispatcher = dispatcher
        self._greetings = greetings
        self._router = router
        self._graphs = graphs
        self._special = special
        self._thresholds = thresholds
        self._owner = owner
        self._consent_check = consent_check
        self._typed_consent = typed_consent
        self._choice_check = choice_check
        """None: no model checks an option answer naming no option, so none is taken."""
        self._inbound_session_binding = inbound_session_binding

    async def __call__(self, message: InboundMessage) -> TurnReply:
        accepted = await self._gateway.accept(message)
        spec = SpanSpec(
            kind=SpanKind.TURN,
            name="turn",
            trace_key=str(accepted.turn.turn_id),
            session_id=str(accepted.conversation.conversation_id),
            user_key=message.user_key,
            tags=(f"channel:{message.channel}", *_call_tag(message)),
            metadata={
                **message.trace,
                "turn_id": str(accepted.turn.turn_id),
                "created": accepted.created,
            },
            input=message.text or message.button,
        )
        correlation_id = message.trace.get("correlation_id")
        with (
            trace_scope(
                conversation_id=accepted.conversation.conversation_id,
                turn_id=accepted.turn.turn_id,
                correlation_id=correlation_id if isinstance(correlation_id, str) else None,
            ),
            self._tracer.span(spec) as span,
        ):
            if not accepted.created and accepted.turn.processed_at is not None:
                reply = await self._duplicate(accepted)
            else:
                # A new turn, or a retried delivery of one nobody handled yet (its holder crashed).
                reply = await self._drain(accepted, span)
            span.update(
                output=" | ".join(m.context_text for m in reply.messages if m.context_text) or None,
                metadata={"duplicate": reply.duplicate, "queued": reply.queued}
                | _span_metadata(reply.understanding),
                tags=_span_tags(reply.understanding) or None,
            )
            return reply

    async def _duplicate(self, accepted: Accepted) -> TurnReply:
        replies = await self._session.replies_of(accepted.turn)
        log.info("turn.duplicate", processed=accepted.turn.processed_at is not None)
        return TurnReply(
            conversation_id=accepted.conversation.conversation_id,
            turn_id=accepted.turn.turn_id,
            messages=tuple(replies.messages),
            understanding=replies.understanding,
            duplicate=True,
            queued=accepted.turn.processed_at is None,
        )

    async def _drain(self, accepted: Accepted, span: SpanHandle) -> TurnReply:
        conversation_id = accepted.conversation.conversation_id
        wanted = accepted.turn.turn_id
        reply = TurnReply(
            conversation_id=conversation_id,
            turn_id=wanted,
            queued=True,
            duplicate=not accepted.created,
        )
        # One lease token per drain (like the runtime's per-wake token): two drains of one
        # process never hold the same conversation at once.
        token = self._gateway.lease_token(self._owner)
        phases = _Phases()
        while True:
            record = await self._gateway.acquire(conversation_id, owner=token)
            if record is None:
                log.info("turn.queued_behind_lease")
                return reply
            try:
                while batch := await self._gateway.next_batch(conversation_id):
                    try:
                        produced = await self._handle_or_abandon(
                            record, batch, token=token, span=span, phases=phases
                        )
                    finally:
                        span.update(metadata=phases.metadata())
                    if produced is None:
                        return reply
                    record, turn_reply = produced
                    if wanted in {turn.turn_id for turn in batch}:
                        reply = turn_reply
                    # Renew the lease before the next batch (same token, fresh version).
                    renewed = await self._gateway.acquire(conversation_id, owner=token)
                    if renewed is None:
                        return reply
                    record = renewed
            finally:
                await self._gateway.release(conversation_id, owner=token)
            # A turn inserted after the last read but before the release has no holder yet.
            if not await self._gateway.next_batch(conversation_id):
                return reply

    async def _handle_or_abandon(
        self,
        record: ConversationStateRecord,
        batch: Sequence[TurnRecord],
        *,
        token: str,
        span: SpanHandle,
        phases: _Phases,
    ) -> tuple[ConversationStateRecord, TurnReply] | None:
        """Handle a batch. A turn that fails for a bug or a configuration fault is closed with
        an apology (so it never blocks later turns); a lost lease leaves it to the new holder
        (returns None). The failure is caught here, so the turn span is marked failed here."""
        try:
            return await self._handle_batch(record, batch, token=token, phases=phases)
        except LeaseLost:
            log.warning("turn.lease_lost")
            span.update(metadata={"lease_lost": True})
            return None
        except Exception as error:
            log.exception("turn.failed", error=type(error).__name__)
            span.update(
                error=type(error).__name__,
                error_detail=str(error),
                metadata={"failed": True, "failed_turn_id": str(batch[0].turn_id)},
                tags=("failed",),
            )
            await self._session.abandon(record, batch, reason=type(error).__name__, token=token)
            if isinstance(error, ModelNotConfigured):
                raise
            refreshed = await self._gateway.acquire(record.conversation_id, owner=token)
            if refreshed is None:
                return None
            return refreshed, TurnReply(
                conversation_id=record.conversation_id,
                turn_id=batch[0].turn_id,
                messages=(self._session.replies.plain(self._session.replies.text.apology),),
            )

    async def _handle_batch(
        self,
        record: ConversationStateRecord,
        batch: Sequence[TurnRecord],
        *,
        token: str,
        phases: _Phases,
    ) -> tuple[ConversationStateRecord, TurnReply]:
        first = batch[0]
        await self._bind_inbound_session(first)
        turn = Turn(id=TurnId(first.turn_id), text=batch_text(batch), button=batch_button(batch))
        with phases.timed("load"):
            context = await self._session.load(record, arrived_at=first.created_at)
        call_id = voice_call_id(first)
        progress = TurnProgress(
            state=context.state,
            open={
                tid: view
                for tid, view in context.open.items()
                if view.voice_handoff_call_id is None or view.voice_handoff_call_id == call_id
            },
            objectives=context.objectives,
            customer_fetch=context.customer_fetch,
        )
        stored = _stored_plan(batch)
        if stored is not None:
            # The plan was stored before an earlier dispatch that did not finish.
            log.info("turn.replayed_plan", rule=stored.rule)
            understanding = stored
        else:
            with phases.timed("reading"):
                understanding = await self._understand(context, turn, progress, first)
            if not await self._session.record_plan(record, batch, understanding, token=token):
                raise LeaseLost(
                    f"conversation {record.conversation_id}: lease lost before dispatch"
                )
        if understanding.sentiment is not None:
            signal_turns = counted(progress.state.signal_turns, understanding.sentiment)
            progress.state = progress.state.model_copy(update={"signal_turns": signal_turns})
        plan = understanding.plan
        if plan is None:  # pragma: no cover - a stored or new record always carries its plan
            raise ValueError("turn record without a plan")
        log.info("rules.decided", rule=plan.rule, action=plan.action.kind)
        if isinstance(plan.action, PostToAgent | PostToTeam):
            posted = await self._session.post_to_agent(
                TraversalId(plan.action.traversal_id), turn.text or turn.button or ""
            )
            if not posted:  # The person released the task meanwhile.
                log.warning("agent.post_missed", traversal_id=str(plan.action.traversal_id))
                progress.posted = False
        reading = understanding.reading
        scope = DispatchScope(
            conversation_id=record.conversation_id,
            channel=context.channel,
            turn=turn,
            voice_call_id=call_id,
            request=reading.requests[0] if reading is not None and reading.requests else None,
            placement=understanding.placement,
            lane_placement=understanding.lane_placement,
            worded=reading is not None,
            tone=self._sentiment.tone(understanding.sentiment),
            more_requests=reading is not None and reading.more_requests,
            offer=self._held_offer(context, turn, progress),
        )
        greeting_due = not context.has_outbound and allows_welcome(plan)
        async with self._greetings.first_reply(
            record.conversation_id, context.state.contact, due=greeting_due
        ):
            with phases.timed("dispatch"):
                await self._dispatcher.run(plan, scope, progress)
            _keep_live_requests(progress)
            understanding = self._with_target(understanding, progress).model_copy(
                update={"start_inputs": progress.start_inputs, "lines": progress.lines}
            )
            with phases.timed("save"):
                saved, messages = await self._session.save(
                    record,
                    context,
                    progress,
                    batch=batch,
                    understanding=understanding,
                    owner=_owner(progress),
                    lease_owner=token,
                )
        reply = TurnReply(
            conversation_id=record.conversation_id,
            turn_id=first.turn_id,
            messages=tuple(messages),
            understanding=understanding,
        )
        return saved, reply

    async def _bind_inbound_session(self, turn: TurnRecord) -> None:
        binding = self._inbound_session_binding
        if binding is None or (session_id := inbound_session_id(turn)) is None:
            return
        try:
            async with asyncio.timeout(INBOUND_SESSION_TIMEOUT_S):
                result = await binding(turn.conversation_id, session_id)
        except Exception as error:
            log.warning("conversation.inbound_session_unavailable", error=type(error).__name__)
            return
        if result is InboundSessionBindingResult.CONFLICT:
            raise InboundSessionConflict()
        if result is InboundSessionBindingResult.UNAVAILABLE:
            log.warning("conversation.inbound_session_unavailable")

    # --- understanding ---------------------------------------------------------------------

    async def _understand(
        self, context: TurnContext, turn: Turn, progress: TurnProgress, first: TurnRecord
    ) -> TurnUnderstanding:
        human = _human_owner(progress)
        active = self._active_run(progress)
        intents = self._intents(progress)
        # Taken once: a refresh while the model reads must not change this turn's rules.
        policy = self._guardrails.current if self._guardrails is not None else None
        # A typed message in a human-owned chat is read first (an emergency outranks the
        # person); a tapped button goes to the person.
        pending = self._pending(progress, active) if human is None else None
        form = match_form(turn, pending)
        requested = voice_language_request(first)
        text = typed_text(turn)
        emergency_form = form is not None and (
            form.kind is FormKind.HAZARD
            or (form.kind is FormKind.INTENT and form.argument in self._emergency_intents(progress))
        )
        if requested is not None and not emergency_form:
            # Broad ASR language detection can still contain a report of danger. A known
            # explicit language-only control stays fast; suspicious text is read normally.
            needs_reading = (
                text is not None
                and bool(text)
                and (supported_language(requested) is None or self._screen.screen(text).hazard)
            )
            form = None if needs_reading else FormMatch(kind=FormKind.LANGUAGE, argument=requested)
        read: Read | Unread | None = None
        reading_request: ReadingRequest | None = None
        screened: tuple[str, ...] = ()
        if form is None and text:
            reading_input = self._reading_input(context, progress, active, intents, policy)
            reading_request = ReadingRequest(
                tenant_id=self._session.tenant_id,
                conversation_id=context.conversation_id,
                turn_id=turn.id,
                text=text,
                input=reading_input,
            )
            read = await self._reader.read(reading_request)
            if isinstance(read, Unread):
                # The single permitted word match: only when no model answered.
                result = self._screen.screen(text)
                screened = tuple(dict.fromkeys(m.category for m in result.matched))
        label_read = await self._read_label(context, turn, progress, active, form, intents, policy)
        repeats = await self._repeats(context, progress, read or label_read, form, intents)
        rule_input = RuleInput(
            form=form,
            read=read,
            language_request=requested,
            screen_hit=bool(screened),
            voice_handoff_graph_id=(
                self._special.voice_handoff_graph_id
                if progress.state.contact.routing_channel() is ContactChannel.VOICE
                and voice_call_id(first) is not None
                else None
            ),
            voice_handoff_routes=self._special.voice_handoff_routes,
            human_owner=human,
            handed_off=_handed_off(progress) if human is None else (),
            active=active,
            asking=progress.state.asking,
            objectives=progress.objectives,
            intents=intents,
            emergency_intents=self._emergency_intents(progress),
            repeats=repeats,
            text=text,
            label_read=label_read,
            customer_ref=progress.state.confirmed_ref,
            message_at=first.created_at,
            unclear_turns=progress.state.unclear_turns,
            menu_turns=progress.state.menu_turns,
            unfit_answers=progress.state.unfit_answers,
            thresholds=self._thresholds,
            typed_consent=self._typed_consent,
            guardrails=policy,
        )
        plan = decide(rule_input)
        plan, read = await self._read_again(plan, rule_input, read, reading_request)
        checked: Checked | None = None
        if plan.rule == TO_VERIFY_RULE:
            plan, checked = await self._verify(plan, context, turn, active, read, text)
        choice: CheckedChoice | None = None
        if isinstance(plan.action, Deliver) and plan.action.to_check:
            plan, choice = await self._check_choice(plan, context, turn, active, read, text)

        async def front() -> PlacementRecord | None:
            if form is None and isinstance(read, Read) and text:
                jumped = await self._jump_first(context, turn, progress, active, plan, text)
                if jumped is not None:
                    return jumped
                return await self._place_typed(
                    context, turn, progress, active, plan, text, read.reading
                )
            if form is not None:
                return await self._place_tapped(context, turn, progress, active, plan)
            return None

        placement, lane_placement = await asyncio.gather(
            front(), self._place_lane(context, turn, progress, active, plan, text, read)
        )
        if placement is not None and placement.jump is not None and active is not None:
            # The message picks another option of a menu the run asked; the
            # run moves back to it (the plan's own records are dropped: the message was
            # about this run).
            plan = Plan(
                rule=JUMP_RULE,
                action=Jump(traversal_id=active.traversal_id, menu=placement.jump),
                language=plan.language,
            )
        elif (
            placement is not None
            and placement.trigger == "unfit"
            and placement.offered_at is not None
            and active is not None
        ):
            # The reply points to a value given earlier; the pending question
            # is asked afresh and offers it (requests the message also made stay recorded).
            plan = Plan(
                rule=GIVEN_RULE,
                action=Resume(traversal_id=active.traversal_id),
                records=plan.records,
                language=plan.language,
            )
        if read is None and label_read is not None:
            read = label_read
        model_calls = read.model_calls if read is not None else 0
        return TurnUnderstanding(
            placement=placement,
            lane_placement=lane_placement if placement is None or placement.jump is None else None,
            source=_source(form, read, screened),
            form=form.kind.value if form is not None else None,
            reading=read.reading if isinstance(read, Read) else None,
            sentiment=self._sentiment.assess(read.reading, context.state.signal_turns)
            if form is None and isinstance(read, Read)  # a tapped label is not their mood
            else None,
            attempts=[
                AttemptRecord(
                    model_id=a.model_id,
                    position=a.position,
                    ms=a.ms,
                    model_calls=a.model_calls,
                    failure=a.failure.value if a.failure is not None else None,
                )
                for a in (read.attempts if read is not None else ())
            ],
            model_calls=model_calls
            + (checked.model_calls if checked is not None else 0)
            + (choice.model_calls if choice is not None else 0),
            consent=_consent_record(checked),
            choice=_choice_record(choice),
            screen=list(screened),
            plan=plan,
            act=plan.action.kind,
        )

    async def _read_label(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        form: FormMatch | None,
        intents: dict[str, IntentEntry],
        policy: GuardrailPolicy | None,
    ) -> Read | None:
        """A press of the active run's question whose option leads straight
        to a reply is also read, its label as the message. Any other press keeps the fast path
        (no model call); so does a confirmation that gates a write (checked in the graph that
        asks it, so a called graph's confirmation is judged by its own nodes)."""
        if (
            form is None
            or form.kind not in (FormKind.BUTTON, FormKind.OPTION)
            or active is None
            or active.question is None
            or form.traversal_id != active.traversal_id
            or form.node_id != active.question.node_id
            or form.option_id is None
        ):
            return None
        label = next((o.label for o in active.question.options if o.id == form.option_id), None)
        run = progress.open.get(TraversalId(active.traversal_id))
        if not label or run is None:
            return None
        node_id = active.question.node_id
        graph = self._question_graph(run, node_id)
        if (
            graph is None
            or not option_leads_to_reply(graph, node_id, form.option_id)
            or (active.question.node_type == CONFIRM and confirmation_gates_write(graph, node_id))
        ):
            return None
        read = await self._reader.read(
            ReadingRequest(
                tenant_id=self._session.tenant_id,
                conversation_id=context.conversation_id,
                turn_id=turn.id,
                text=label,
                input=self._reading_input(context, progress, active, intents, policy),
            )
        )
        return read if isinstance(read, Read) else None

    def _question_graph(self, run: OpenTraversal, node_id: str) -> CompiledGraph | None:
        """The graph that asks `node_id`: the run's root graph, or a graph it calls (the
        question of a called graph is stored by its own node id)."""
        seen: set[str] = set()
        todo = [run.graph]
        while todo:
            ref = todo.pop(0)
            if ref in seen:
                continue
            seen.add(ref)
            graph = self._graphs.get(ref)
            if graph is None:
                continue
            node = graph.nodes.get(node_id)
            if node is not None and node.spec.ASKS_QUESTION:
                return graph
            todo += [n.spec.graph for n in graph.nodes.values() if isinstance(n.spec, SubgraphSpec)]
        return None

    async def _jump_first(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        plan: Plan,
        text: str,
    ) -> PlacementRecord | None:
        """The plan starts another workflow while the active run
        asks a question; when the message picks another option of a menu this run already
        asked, the run moves back to it instead (`placement.jump`). Only a jump is kept, on
        the same limits as an unfit jump: menus asked this run, a pending question (never a
        wait or a person), nothing else answered. A stop (`Cancel`) is never overridden, and
        a request the run has no option for finds no jump: the plan stands."""
        step = self._placement
        if (
            step is None
            or active is None
            or active.question is None
            or not tries_jump_first(
                plan.action,
                asking=progress.state.asking is not None,
                with_person=_human_owner(progress) is not None,
            )
        ):
            return None
        run = progress.open.get(TraversalId(active.traversal_id))
        full = step.maps.of(run.graph) if run is not None else None
        if run is None or full is None:
            return None
        workflow = shaped(full, step.shape)
        pending = active.question.node_id
        on_screen = next((q.key for q in workflow.questions if q.node_id == pending), None)
        menus = await step.menus(TraversalId(active.traversal_id))
        workflow, asked = with_menus(workflow, menus, on_screen)
        if not asked:
            return None
        chosen = {m.key: m.chosen for m in menus if m.key in asked and m.chosen}
        placed = await step.placer.place(
            PlacementRequest(
                tenant_id=self._session.tenant_id,
                conversation_id=context.conversation_id,
                turn_id=turn.id,
                text=text,
                map=workflow,
                pending=on_screen,
                asked_before=asked,
                chosen=chosen,
                timeout_s=step.unfit_timeout_s,
            )
        )
        if placed.placement is None:
            return None
        kept, dropped = checked(
            workflow, text, placed.placement, pending=on_screen, trigger="unfit"
        )
        kept, gated = jumps_only(kept, asked)
        dropped += gated
        same = [a for a in kept if chosen.get(a.key) == a.value]
        kept = [a for a in kept if a not in same][:1]
        dropped += [f"{a.key}:chosen" for a in same]
        log.info(
            "placement.jump_first",
            graph=run.graph,
            kept=[a.key for a in kept],
            dropped=dropped,
            ms=placed.ms,
        )
        if not kept:
            return None
        return PlacementRecord(
            trigger="unfit",
            graph=run.graph,
            objective=active.objective.id,
            answers=kept,
            proposed=len(placed.placement.answers),
            dropped=dropped,
            ms=placed.ms,
            jump=kept[0].key,
        )

    async def _place(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        plan: Plan,
        text: str,
        reading: Reading,
    ) -> PlacementRecord | None:
        """The rules' plan decides whether the placement reading runs. The
        plan starts a workflow from typed text. Typed text is not delivered to the active
        run's pending question (re-asked, clarified, or not helped), and that question does
        not gate a write, or it does and only a jump back to a menu
        asked before is kept: leaving a confirmation unanswered writes and approves nothing,
        and the confirmation itself is never answered. Typed text
        delivered to the pending question as an answer that is not the whole message, at a
        question that does not gate a write; the pending question itself is never placed.
        Nothing else changes the plan; the answers are kept on the objective at dispatch."""
        step = self._placement
        if step is None:
            return None
        action = plan.action
        replaced: UUID | None = None
        if isinstance(action, Cancel) and action.then is not None:
            action = action.then
        elif isinstance(action, Replace):
            replaced = action.objective
            action = action.start
        intent: str | None = None
        objective: UUID | None = None
        pending: str | None = None
        trigger: Literal["start", "unfit", "ahead"]
        if isinstance(action, Start | PauseAndStart):
            entry = self._router.select(
                action.intent, channel=progress.state.contact.routing_channel()
            )
            if entry is None:
                return None
            trigger, graph, intent = "start", entry.graph, action.intent
        elif (
            isinstance(action, Reask | Clarify | CannotHelp)
            and active is not None
            and active.question is not None
            and progress.state.asking is None
        ):
            run = progress.open.get(TraversalId(active.traversal_id))
            if run is None:
                return None
            trigger, graph, objective = "unfit", run.graph, active.objective.id
            pending = active.question.node_id
        elif (
            isinstance(action, Deliver)
            and active is not None
            and active.question is not None
            and not active.gates_write
            and progress.state.asking is None
            and answers_part(reading, text)
        ):
            run = progress.open.get(TraversalId(active.traversal_id))
            if run is None:
                return None
            trigger, graph, objective = "ahead", run.graph, active.objective.id
            pending = active.question.node_id
        else:
            return None
        full = step.maps.of(graph)
        if full is None:
            return None
        given: tuple[GivenValue, ...] = ()
        targets: frozenset[str] = frozenset()
        if trigger == "start" and self._offer is not None:
            # A `Replace` ("another one") ends `replaced` because the customer wants a
            # different thing of the same kind: its values are what they moved away from,
            # so they are never offered to the new request.
            given, targets = await self._offer.fitting(
                self._offer_scope(context, turn, progress),
                full,
                leave_out=lambda g: g.objective == replaced,
            )
        workflow = shaped(full, step.shape, keep=targets)
        found = candidates(text, value_inputs(workflow.values)) if trigger == "start" else ()
        if not workflow.questions and not found:
            return None
        on_screen = next(
            (q.key for q in workflow.questions if pending is not None and q.node_id == pending),
            None,
        )
        menus: tuple[VisitedMenu, ...] = ()
        asked: frozenset[str] = frozenset()
        if trigger == "unfit" and active is not None:
            menus = await step.menus(TraversalId(active.traversal_id))
            workflow, asked = with_menus(workflow, menus, on_screen)
        placing: Awaitable[Placed] = (
            step.placer.place(
                PlacementRequest(
                    tenant_id=self._session.tenant_id,
                    conversation_id=context.conversation_id,
                    turn_id=turn.id,
                    text=text,
                    map=workflow,
                    pending=on_screen,
                    asked_before=asked,
                    chosen={m.key: m.chosen for m in menus if m.key in asked and m.chosen},
                    timeout_s=step.start_timeout_s if trigger == "start" else step.unfit_timeout_s,
                    given=given,
                    meaning=_meaning(reading, intent),
                )
            )
            if workflow.questions
            else _nothing_placed()
        )
        value_read: Awaitable[ValuesRead] = (
            step.values.read(
                ValueRequest(
                    tenant_id=self._session.tenant_id,
                    conversation_id=context.conversation_id,
                    turn_id=turn.id,
                    text=text,
                    candidates=found,
                    timeout_s=step.start_timeout_s,
                )
            )
            if found
            else _no_values()
        )
        placed, values = await asyncio.gather(placing, value_read)
        kept, dropped = (
            checked(workflow, text, placed.placement, pending=on_screen, trigger=trigger)
            if placed.placement is not None
            else ([], [])
        )
        taken, refused = (
            decided(text, found, values.reading) if values.reading is not None else ([], [])
        )
        if taken or refused:
            kept += [
                KeptAnswer(key=key, value=v.value, label=v.label)
                for v in taken
                for key in v.input.keys
            ]
            dropped += [f"value.{r}" for r in refused]
        if given:
            reused, refused_reuse = checked_reuse(
                workflow,
                text,
                placed.placement,
                given,
                answered=frozenset(a.key for a in kept),
                pending=on_screen,
            )
            kept += reused
            dropped += refused_reuse
        if found:
            log.info(
                "value_reading.read",
                graph=graph,
                candidates=len(found),
                kept=[v.input.name for v in taken],
                dropped=refused,
                ms=values.ms,
                failure=values.failure,
            )
        if active is not None and active.gates_write and trigger == "unfit":
            kept, gated = jumps_only(kept, asked)
            dropped += gated
        chosen = {m.key: m.chosen for m in menus if m.key in asked}
        same = [a for a in kept if a.key in chosen and a.value == chosen[a.key]]
        kept = [a for a in kept if a not in same]
        dropped += [f"{a.key}:chosen" for a in same]
        record = PlacementRecord(
            trigger=trigger,
            graph=graph,
            intent=intent,
            objective=objective,
            answers=kept,
            proposed=len(placed.placement.answers) if placed.placement is not None else 0,
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
            jump=next((a.key for a in kept if a.key in asked), None),
            given=len(given),
        )
        log.info(
            "placement.read",
            trigger=record.trigger,
            graph=graph,
            kept=[a.key for a in kept],
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
            jump=record.jump,
            given=len(given),
            reused=[a.key for a in kept if a.origin == "given"],
        )
        return record

    def _held_offer(
        self, context: TurnContext, turn: Turn, progress: TurnProgress
    ) -> HeldOffer | None:
        """The given-value offer at the held question of the background run
        brought to the front during dispatch (no message asks it: the hand-over)."""
        offer = self._offer
        if offer is None:
            return None

        async def at_held(run: OpenTraversal) -> PlacementRecord | None:
            if run.pending is None or run.case_id is None:
                return None
            objective = progress.objective(run.case_id)
            return await offer.at_hand_over(
                self._offer_scope(context, turn, progress),
                graph=run.graph,
                intent=objective.intent if objective is not None else None,
                node_id=run.pending.node_id,
                run=run.traversal_id,
                objective=run.case_id,
                offer_pending=not run.pending.options,
            )

        return at_held

    def _offer_scope(
        self, context: TurnContext, turn: Turn, progress: TurnProgress, text: str = ""
    ) -> OfferScope:
        return OfferScope(
            conversation_id=context.conversation_id,
            turn_id=turn.id,
            confirmed=progress.state.confirmed_customer,
            text=text,
        )

    async def _place_lane(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        plan: Plan,
        text: str | None,
        read: Read | Unread | None,
    ) -> PlacementRecord | None:
        """The request that starts in the background this turn is placed as a
        start of its own (beside the front one's placement): values the message gives for its
        workflow, and values given earlier (keep-or-change); a tap places only the latter."""
        record = next(
            (r for r in plan.records if isinstance(r, RecordObjective) and r.background), None
        )
        if record is None:
            return None
        start = Plan(rule=plan.rule, action=Start(intent=record.intent, details=record.details))
        if isinstance(read, Read) and text:
            return await self._place(context, turn, progress, active, start, text, read.reading)
        return await self._place_tapped(context, turn, progress, active, start)

    async def _place_typed(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        plan: Plan,
        text: str,
        reading: Reading,
    ) -> PlacementRecord | None:
        """The placement of a typed message (`_place`), and values given earlier offered on
        every start and return: a queued objective started
        or a failed one retried, a paused run resumed, and a reply that does not fit the
        pending question (offered beside the placement reading, run together: a jump it finds
        wins)."""
        action = plan.action
        if isinstance(action, StartObjective | Retry | Resume):
            return await self._offer_return(context, turn, progress, active, action, text)
        placing = self._place(context, turn, progress, active, plan, text, reading)
        if (
            self._offer is None
            or not isinstance(action, Reask | Clarify | CannotHelp)
            or active is None
            or active.question is None
            or active.question.options
            or progress.state.asking is not None
        ):
            return await placing
        run = progress.open.get(TraversalId(active.traversal_id))
        if run is None:
            return await placing
        offering = self._offer.at_question(
            self._offer_scope(context, turn, progress, text),
            graph=run.graph,
            node_id=active.question.node_id,
            run=run.traversal_id,
            objective=active.objective.id,
            trigger="unfit",
        )
        placed, offered = await asyncio.gather(placing, offering)
        if offered is None or (placed is not None and placed.jump is not None):
            return placed
        if placed is None:
            return offered
        return offered.model_copy(
            update={
                "answers": [*placed.answers, *offered.answers],
                "proposed": placed.proposed + offered.proposed,
                "dropped": [*placed.dropped, *offered.dropped],
                "ms": max(placed.ms, offered.ms),
            }
        )

    async def _offer_return(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        action: StartObjective | Retry | Resume,
        text: str,
    ) -> PlacementRecord | None:
        """A start with no request to place (a yes to "next up", a queued or
        failed objective started) is offered the given values that fit its workflow; a
        paused run resumed at a question is offered them at that question. The active run
        shown again is no return; a question with options, a wait or a person never takes
        a value."""
        offer = self._offer
        if offer is None:
            return None
        scope = self._offer_scope(context, turn, progress, text)
        if isinstance(action, Resume):
            run = progress.open.get(TraversalId(action.traversal_id))
            if (
                run is None
                or run.pending is None
                or run.pending.options
                or run.case_id is None
                or run.case_id == progress.state.objectives.active
                or run.status is TraversalStatus.WAITING_HUMAN
                or (active is not None and active.traversal_id == run.traversal_id)
            ):
                return None
            return await offer.at_question(
                scope,
                graph=run.graph,
                node_id=run.pending.node_id,
                run=run.traversal_id,
                objective=run.case_id,
                trigger="return",
            )
        entry = self._router.select(action.intent, channel=progress.state.contact.routing_channel())
        if entry is None:
            return None
        return await offer.at_start(
            scope, graph=entry.graph, intent=action.intent, objective=action.objective
        )

    async def _place_tapped(
        self,
        context: TurnContext,
        turn: Turn,
        progress: TurnProgress,
        active: ActiveRun | None,
        plan: Plan,
    ) -> PlacementRecord | None:
        """A tapped start is offered the conversation's given
        values too, and so is a tapped yes to "next up" or to going back. Only
        when one fits a question of the workflow is the placement reading called (one model
        call), with no message and only those questions: a tap says nothing, so only reuse
        can be kept."""
        action = plan.action
        if isinstance(action, Cancel) and action.then is not None:
            action = action.then
        if isinstance(action, StartObjective | Retry | Resume):
            return await self._offer_return(context, turn, progress, active, action, "")
        if self._offer is None or not isinstance(action, Start | PauseAndStart):
            return None
        entry = self._router.select(action.intent, channel=progress.state.contact.routing_channel())
        if entry is None:
            return None
        return await self._offer.at_start(
            self._offer_scope(context, turn, progress), graph=entry.graph, intent=action.intent
        )

    async def _read_again(
        self,
        plan: Plan,
        rule_input: RuleInput,
        read: Read | Unread | None,
        request: ReadingRequest | None,
    ) -> tuple[Plan, Read | Unread | None]:
        """Before the rules tell the customer we
        are already on what they asked (`request.restated`), or deliver an answer beside
        a request for the same workflow (`reads_again`), the same message is read once more
        by the deeper reading (more thinking, its own budget), and the rules decide on that
        reading. The quick reading often reads a request for another one of the
        active workflow's kind (another account, item or period) as the same one again; the
        deeper reading tells them apart. Only this rare path pays for
        it. When the deeper reading fails, the first plan stands."""
        if (
            not reads_again(rule_input, plan)
            or self._second_reader is None
            or not isinstance(read, Read)
            or request is None
        ):
            return plan, read
        second = await self._second_reader.read(request)
        attempts = read.attempts + second.attempts
        if not isinstance(second, Read):
            log.info("reading.second", read=False, kept=plan.rule)
            return plan, Read(reading=read.reading, attempts=attempts)
        again = decide(replace(rule_input, read=second))
        log.info("reading.second", read=True, kept=plan.rule, decided=again.rule)
        return again, Read(reading=second.reading, attempts=attempts)

    async def _verify(
        self,
        plan: Plan,
        context: TurnContext,
        turn: Turn,
        active: ActiveRun | None,
        read: Read | Unread | None,
        text: str | None,
    ) -> tuple[Plan, Checked | None]:
        """`typed_consent: verified`: one narrow check that the typed yes is purely a yes to
        the exact question asked; anything else (no, doubt, a failure, no time left) asks the
        question again, to be tapped."""
        question = active.question if active is not None else None
        if question is None or not isinstance(read, Read) or not text:
            return self._unverified(plan), None
        checked = await self._consent_check.check(
            ConsentRequest(
                tenant_id=self._session.tenant_id,
                conversation_id=context.conversation_id,
                turn_id=turn.id,
                question=question.prompt.text,
                options=tuple(o.label for o in question.options),
                text=text,
                spent_s=sum(a.ms for a in read.attempts) / 1000,
            )
        )
        log.info(
            "consent.checked",
            consents=checked.consents,
            no_model_answered=checked.verdict is None,
            no_time_left=not checked.attempts,
            model_calls=checked.model_calls,
            ms=checked.ms,
        )
        if checked.consents:
            return plan.model_copy(update={"rule": VERIFIED_RULE}), checked
        return self._unverified(plan), checked

    @staticmethod
    def _unverified(plan: Plan) -> Plan:
        return Plan(rule=UNVERIFIED_RULE, action=Reask(by_button=True), language=plan.language)

    async def _check_choice(
        self,
        plan: Plan,
        context: TurnContext,
        turn: Turn,
        active: ActiveRun | None,
        read: Read | Unread | None,
        text: str | None,
    ) -> tuple[Plan, CheckedChoice | None]:
        """A typed option answer whose option is not said in the message
        is checked once by the model against the exact question; only a choice the check
        confirms is delivered. Anything else (no, doubt, a failure, no time left, no check
        configured) asks the question again: nothing is chosen for the customer. The plan's
        records (requests kept for later) stand either way, and a request kept for later is
        acknowledged ("noted") before the question, as other kept requests are."""
        action = plan.action
        question = active.question if active is not None else None
        label = None
        if question is not None and isinstance(action, Deliver):
            label = next((o.label for o in question.options if o.id == action.button), None)
        noted = any(isinstance(r, RecordObjective) for r in plan.records)
        not_chosen = plan.model_copy(update={"rule": NOT_CHOSEN_RULE, "action": Reask(noted=noted)})
        if (
            self._choice_check is None
            or question is None
            or label is None
            or not isinstance(action, Deliver)
            or not isinstance(read, Read)
            or not text
        ):
            return not_chosen, None
        choice = await self._choice_check.check(
            ChoiceRequest(
                tenant_id=self._session.tenant_id,
                conversation_id=context.conversation_id,
                turn_id=turn.id,
                question=question.prompt.text,
                options=tuple(o.label for o in question.options),
                option=label,
                text=text,
                spent_s=sum(a.ms for a in read.attempts) / 1000,
            )
        )
        log.info(
            "choice.checked",
            chosen=choice.chosen,
            no_model_answered=choice.verdict is None,
            model_calls=choice.model_calls,
            ms=choice.ms,
        )
        if not choice.chosen:
            return not_chosen, choice
        checked = action.model_copy(update={"to_check": False})
        return plan.model_copy(update={"action": checked}), choice

    def _active_run(self, progress: TurnProgress) -> ActiveRun | None:
        """The active objective with its live run; one without a live run, or whose run waits
        for a person (the bot cannot continue it), counts as nothing active."""
        objective = progress.objectives.active
        if objective is None or objective.live_run is None:
            return None
        run = progress.open.get(objective.live_run)
        if run is None or run.status is TraversalStatus.WAITING_HUMAN:
            return None
        graph = self._graphs.get(run.graph)
        handler_id = graph.on_human_request if graph is not None else None
        handler = (
            graph.nodes.get(handler_id) if graph is not None and handler_id is not None else None
        )
        question = run.pending
        return ActiveRun(
            objective=objective,
            traversal_id=run.traversal_id,
            question=question,
            asked_at=run.pending_asked_at,
            allows_human_request=handler_id is not None,
            keeps_human_request_on_voice=handler is not None
            and (
                run.graph_id == self._special.emergency_graph_id
                or isinstance(handler.spec, HandoffSpec)
            ),
            gates_write=_gates_write(run, self._graphs),
        )

    def _pending(self, progress: TurnProgress, active: ActiveRun | None) -> PendingQuestion | None:
        asking = progress.state.asking
        if asking is not None:
            return PendingQuestion(question=self._session.replies.conversation_question(asking))
        if active is not None and active.question is not None:
            return PendingQuestion(
                question=active.question,
                traversal_id=TraversalId(active.traversal_id),
                numbered=not (active.gates_write and active.question.node_type == CONFIRM),
            )
        return None

    def _intents(self, progress: TurnProgress) -> dict[str, IntentEntry]:
        """The routable catalog for this contact's channel, without the special graphs."""
        channel = progress.state.contact.routing_channel()
        special = {
            self._special.emergency_graph_id,
            self._special.handoff_graph_id,
            self._special.voice_handoff_graph_id,
        }
        return {
            e.intent: e
            for e in self._router.catalog.entries()
            if is_eligible(e, channel) and e.graph_id not in special
        }

    def _emergency_intents(self, progress: TurnProgress) -> frozenset[str]:
        """The emergency graph's intents for this contact's channel: the menu shows their
        buttons, so a tap on one must start the emergency."""
        channel = progress.state.contact.routing_channel()
        return frozenset(
            e.intent
            for e in self._router.catalog.for_graph(self._special.emergency_graph_id)
            if is_eligible(e, channel)
        )

    def _reading_input(
        self,
        context: TurnContext,
        progress: TurnProgress,
        active: ActiveRun | None,
        intents: dict[str, IntentEntry],
        policy: GuardrailPolicy | None,
    ) -> ReadingInput:
        state = progress.state
        question: QuestionLine | None = None
        if state.asking is not None:
            need = self._session.replies.conversation_question(state.asking)
            question = QuestionLine(
                asked_for=CONVERSATION,
                node_type=need.node_type,
                prompt=need.prompt.text,
                options=need.options,
                asked_at=state.asking.asked_at,
            )
        elif active is not None and active.question is not None:
            asked = active.question
            question = QuestionLine(
                asked_for=active.objective.id.hex,
                node_type=asked.node_type,
                prompt=asked.prompt.text,
                options=asked.options,
                slot_name=asked.slot.name if asked.slot is not None else None,
                slot_type=asked.slot.type if asked.slot is not None else None,
                slot_pattern=asked.slot.pattern if asked.slot is not None else None,
                asked_at=active.asked_at,
            )
        objectives = progress.objectives
        lines: list[ObjectiveLine] = []
        if objectives.active is not None:
            run = (
                progress.open.get(objectives.active.live_run)
                if objectives.active.live_run
                else None
            )
            lines.append(
                self._line(
                    objectives.active,
                    _status(run, "ACTIVE"),
                    waiting_for=run.wait_reason
                    if run is not None and run.pending is None
                    else None,
                    serving=run.serving if run is not None else None,
                )
            )
        for paused in objectives.paused:
            run = progress.open.get(paused.live_run) if paused.live_run else None
            status = _status(run, "PAUSED")
            waiting_for = run.wait_reason if run is not None and status == WITH_TEAM else None
            lines.append(
                self._line(
                    paused,
                    status,
                    waiting_for=waiting_for,
                    serving=run.serving if run is not None else None,
                )
            )
        if objectives.background is not None:
            # The customer has not been asked anything about it yet; to them it
            # is still waiting to start (it comes forward when the active one ends).
            lines.append(self._line(objectives.background, "NOT_STARTED"))
        lines += [self._line(o, "NOT_STARTED") for o in objectives.queued]
        lines += [
            self._line(o, "FAILED" if o.last_run_status is TraversalStatus.FAILED else "DONE")
            for o in objectives.recent
        ]
        emergency = self._router.catalog.for_graph(self._special.emergency_graph_id)
        confirmed = state.confirmed_customer
        return ReadingInput(
            question=question,
            objectives=tuple(lines),
            intents=tuple(intents.values()),
            recent=context.recent,
            customer=CustomerSummary(
                account_confirmed=confirmed is not None,
                confirmed_at=confirmed.confirmed_at if confirmed is not None else None,
                known_accounts=len(context.refs),
            ),
            hazard_definition=emergency[0].description if emergency else DEFAULT_HAZARD_DEFINITION,
            examples=self._examples,
            covers={i: self._covers(e.graph) for i, e in intents.items()}
            if self._covers is not None
            else {},
            restricted_topics=policy.topic_meanings if policy is not None else {},
            spoken=state.contact.routing_channel() is ContactChannel.VOICE,
        )

    def _line(
        self,
        objective: Objective,
        status: str,
        *,
        waiting_for: str | None = None,
        serving: Mapping[str, str] | None = None,
    ) -> ObjectiveLine:
        entry = self._router.catalog.get(objective.intent) if objective.intent else None
        return ObjectiveLine(
            id=objective.id.hex,
            intent=objective.intent,
            title=entry.title if entry is not None else (objective.intent or ""),
            status=status,
            details=objective.details,
            waiting_for=waiting_for,
            serving=serving or {},
        )

    async def _repeats(
        self,
        context: TurnContext,
        progress: TurnProgress,
        read: Read | Unread | None,
        form: FormMatch | None,
        intents: dict[str, IntentEntry],
    ) -> dict[str, RepeatMatch]:
        """`find_repeat` for each new intent the turn asks for. An objective on this agenda
        (paused or queued, at any age) is matched from the agenda itself."""
        wanted: list[str] = []
        if isinstance(read, Read):
            # A request about an earlier objective of another intent is a new request.
            wanted = [
                r.intent
                for r in read.reading.requests
                if r.refers_to is None or _other_intent(progress, r.refers_to, r.intent)
            ]
        elif form is not None and form.kind is FormKind.INTENT and form.argument:
            wanted = [form.argument]
        active = progress.objectives.active
        confirmed = progress.state.confirmed_ref
        wanted = [
            i
            for i in dict.fromkeys(wanted)
            if i in intents and (active is None or not continues(active, i, confirmed))
        ]
        if not wanted:
            return {}
        refs = await self._session.collect_refs(context)
        customer = confirmed if confirmed is not None else (refs[0] if len(refs) == 1 else None)
        background = progress.objectives.background
        on_agenda = (
            *progress.objectives.paused,
            *((background,) if background is not None else ()),
            *progress.objectives.queued,
        )
        matches: dict[str, RepeatMatch] = {}
        for intent in wanted:
            mine = next(
                (
                    o
                    for o in on_agenda
                    if o.intent == intent
                    and (confirmed is None or o.customer_ref in (None, confirmed))
                ),
                None,
            )
            if mine is not None:
                matches[intent] = RepeatMatch(objective=mine)
                continue
            found = await self._objectives.find_repeat(
                intent,
                conversation_id=context.conversation_id,
                customer_ref=customer,
                now=self._clock.now(),
                graph_id=intents[intent].graph_id,
            )
            if found is not None:
                matches[intent] = found
        return matches

    def _with_target(
        self, understanding: TurnUnderstanding, progress: TurnProgress
    ) -> TurnUnderstanding:
        tid = progress.touched
        if tid is None:
            return understanding
        traversal = progress.open.get(tid)
        graph = traversal.graph_id if traversal is not None else None
        if graph is None:
            objective = progress.objective(progress.case_of(tid))
            entry = (
                self._router.catalog.get(objective.intent)
                if objective is not None and objective.intent
                else None
            )
            graph = entry.graph_id if entry is not None else None
        return understanding.model_copy(
            update={"target_traversal_id": str(tid), "target_graph": graph}
        )


def _other_intent(progress: TurnProgress, refers_to: str, intent: str) -> bool:
    """The rules treat this request as new (another intent, or `refers_to` that names no reachable
    objective), so its repeat is looked up like any new request's."""
    try:
        objective = progress.objective(UUID(refers_to))
    except ValueError:
        return True
    confirmed = progress.state.confirmed_ref
    if objective is None or (
        confirmed is not None and objective.customer_ref not in (None, confirmed)
    ):
        return True
    return objective.intent != intent


def _choice_record(choice: CheckedChoice | None) -> ChoiceRecord | None:
    if choice is None:
        return None
    return ChoiceRecord(
        chosen=choice.chosen,
        verdict=choice.verdict.model_dump(mode="json") if choice.verdict is not None else None,
        attempts=[
            AttemptRecord(
                model_id=a.model_id,
                position=a.position,
                ms=a.ms,
                model_calls=a.model_calls,
                failure=a.failure.value if a.failure is not None else None,
            )
            for a in choice.attempts
        ],
    )


def _consent_record(checked: Checked | None) -> ConsentRecord | None:
    if checked is None:
        return None
    return ConsentRecord(
        consents=checked.consents,
        verdict=checked.verdict.model_dump(mode="json") if checked.verdict is not None else None,
        attempts=[
            AttemptRecord(
                model_id=a.model_id,
                position=a.position,
                ms=a.ms,
                model_calls=a.model_calls,
                failure=a.failure.value if a.failure is not None else None,
            )
            for a in checked.attempts
        ],
    )


def _stored_plan(batch: Sequence[TurnRecord]) -> TurnUnderstanding | None:
    """The plan an earlier attempt stored for this batch (every turn of it carries it)."""
    records = [parse_understanding(turn.understanding) for turn in batch]
    first = records[0]
    if first is None or first.plan is None or first.source == "legacy":
        return None
    return first if all(r == first for r in records) else None


def _source(
    form: FormMatch | None, read: Read | Unread | None, screened: tuple[str, ...]
) -> Source:
    if form is not None:
        return "form"
    if isinstance(read, Read):
        return "model"
    return "screen" if screened else "none"


def _span_metadata(
    understanding: TurnUnderstanding | None,
) -> dict[str, str | int | float | bool | None]:
    if understanding is None:
        return {}
    plan = understanding.plan
    return {
        "failure": understanding.failure,
        "understanding.source": understanding.source,
        "form": understanding.form,
        "reading.models": ",".join(a.model_id for a in understanding.attempts) or None,
        "reading.failures": ",".join(a.failure for a in understanding.attempts if a.failure)
        or None,
        "reading.model_calls": understanding.model_calls,
        "reading.ms": sum(a.ms for a in understanding.attempts),
        "consent.checked": understanding.consent is not None,
        "consent.passed": understanding.consent.consents
        if understanding.consent is not None
        else None,
        "screen.hit": bool(understanding.screen),
        "screen.categories": ",".join(understanding.screen) or None,
        "rule": plan.rule if plan is not None else understanding.rule,
        "action": plan.action.kind if plan is not None else understanding.act,
        "intent": getattr(plan.action, "intent", None) if plan is not None else None,
        "target_graph": understanding.target_graph,
        "target_traversal_id": understanding.target_traversal_id,
        "hazard": bool(understanding.reading and understanding.reading.hazard),
        "start_inputs.names": _start_input_names(understanding.start_inputs),
        **_placement_metadata(understanding.placement),
        **_lines_metadata(understanding),
    }


def _lines_metadata(
    understanding: TurnUnderstanding,
) -> dict[str, str | int | float | bool | None]:
    """How the start acknowledgement and the other lines were worded (no text)."""
    if not understanding.lines:
        return {}
    ack = next((r for r in understanding.lines if r.kind == "start"), None)
    return {
        "lines.kinds": ",".join(r.kind for r in understanding.lines),
        "lines.sources": ",".join(r.source for r in understanding.lines),
        "lines.ms": max(r.ms for r in understanding.lines),
        "ack.source": ack.source if ack is not None else None,
        "ack.ms": ack.ms if ack is not None else None,
    }


def _placement_metadata(
    placement: PlacementRecord | None,
) -> dict[str, str | int | float | bool | None]:
    """What the placement kept, by masked label (never said to the customer)."""
    if placement is None:
        return {}
    answers = ",".join(f"{a.key}={a.label}" for a in placement.answers)
    return {"placement.trigger": placement.trigger, "placement.answers": answers or None}


MAX_CALL_TAG = 80


def _call_tag(message: InboundMessage) -> tuple[str, ...]:
    """`call:<id>` when the channel named the phone call, so one call's turns filter together."""
    call_id = message.trace.get("call_id")
    if isinstance(call_id, str) and 0 < len(call_id) <= MAX_CALL_TAG:
        return (f"call:{call_id}",)
    return ()


def _span_tags(understanding: TurnUnderstanding | None) -> tuple[str, ...]:
    """Trace tags a dashboard filters on: the action taken, a failed turn (also on a repeat
    delivery of one), and a request for a person."""
    if understanding is None:
        return ()
    action = understanding.action_kind or understanding.act
    tags = [f"action:{action}"] if action else []
    if understanding.failure:
        tags.append("failed")
    if understanding.action_kind == "PassHumanRequest":
        tags.append("handoff_requested")
    return tuple(tags)


def _start_input_names(audit: Mapping[str, JsonValue]) -> str | None:
    """Names and origins of the start inputs filled, never values."""
    filled = audit.get("filled")
    if not isinstance(filled, dict):
        return None
    named = [
        f"{name}:{record.get('origin')}"
        for name, record in filled.items()
        if isinstance(record, dict)
    ]
    return ",".join(named) or None


def _human_owner(progress: TurnProgress) -> TraversalId | None:
    """The run whose person owns the chat, from any conversation of the
    customer; a run only with the team owns nothing."""
    requested = progress.state.person_requested
    for traversal in progress.open.values():
        if not _phone_transfer(progress, traversal) and with_person(traversal, requested):
            return traversal.traversal_id
    return None


def _handed_off(progress: TurnProgress) -> tuple[HandedOff, ...]:
    """This conversation's objectives with the team, the active seat
    first, then the newest pause first. Another conversation's are not this chat's concern."""
    agenda = progress.state.objectives
    order = [o for o in (agenda.active, *reversed(agenda.paused)) if o is not None]
    requested = progress.state.person_requested
    found: dict[UUID, OpenTraversal] = {
        view.case_id: view
        for view in progress.open.values()
        if view.case_id is not None
        and not _phone_transfer(progress, view)
        and with_team(view, requested)
    }
    return tuple(
        HandedOff(traversal_id=found[case].traversal_id, objective=progress.objective(case))
        for case in order
        if case in found
    )


def _phone_transfer(progress: TurnProgress, view: OpenTraversal) -> bool:
    return (
        progress.state.contact.routing_channel() is ContactChannel.VOICE
        and view.task is not None
        and view.task.voice_transfer
    )


def _keep_live_requests(progress: TurnProgress) -> None:
    """Forget person requests whose task is no longer active (released, cancelled)."""
    requested = progress.state.person_requested
    if not requested:
        return
    live = {view.task.task_id for view in progress.open.values() if view.task is not None}
    kept = tuple(t for t in requested if t in live)
    if kept != requested:
        progress.state = progress.state.model_copy(update={"person_requested": kept})


WITH_TEAM = "WITH_TEAM"
"""Reading input status of an objective whose run waits for a person nobody picked up yet: the
reader sees it is neither running nor paused by the customer."""


def _status(run: OpenTraversal | None, otherwise: str) -> str:
    return (
        WITH_TEAM if run is not None and run.status is TraversalStatus.WAITING_HUMAN else otherwise
    )


def _owner(progress: TurnProgress) -> ConversationOwner:
    human = _human_owner(progress)
    return ConversationOwner.AGENT if human is not None else ConversationOwner.AUTOMATION


def tries_jump_first(action: object, *, asking: bool, with_person: bool) -> bool:
    """A plan that starts another workflow (`Start`, `PauseAndStart`), or the same
    one for a different thing (`Replace`, another option of a menu this run asked keeps the
    run and its progress), may give way to a jump in the active run; a stop (`Cancel`, with or
    without a start after it), the engine's own question, or a person on the case never does."""
    return isinstance(action, Start | PauseAndStart | Replace) and not asking and not with_person


def answers_part(reading: Reading, text: str) -> bool:
    """The reading's answer quotes only part of the message (the rest may answer later
    questions)."""
    answer = reading.answer
    if answer is None or answer.whole_message:
        return False
    quote = " ".join((answer.quote or "").split()).casefold()
    return bool(quote) and quote != " ".join(text.split()).casefold()


def _meaning(reading: Reading, intent: str | None) -> str:
    """The reading's plain-English meaning for the placement reading: the
    request for the workflow being placed, else every request's, joined."""
    own = [r.means for r in reading.requests if r.intent == intent and r.means]
    said = own or [r.means for r in reading.requests if r.means]
    return "; ".join(said)


async def _nothing_placed() -> Placed:
    return Placed(placement=None, ms=0)


async def _no_values() -> ValuesRead:
    return ValuesRead(reading=None, ms=0)


def jumps_only(kept: list[KeptAnswer], asked: frozenset[str]) -> tuple[list[KeptAnswer], list[str]]:
    """At a question that gates a write only a jump back to a menu asked before is kept; any
    other answer is dropped (`<key>:gated`). The confirmation itself is never answered."""
    return [a for a in kept if a.key in asked], [
        f"{a.key}:gated" for a in kept if a.key not in asked
    ]


def _gates_write(run: OpenTraversal, graphs: GraphRegistry) -> bool:
    """A pending `CONFIRM` gates a write when its `yes` leads to a confirmed
    `ACT` (the V009 guard), judged in the graph that asks it: the root graph or the called
    graph the run is inside (the top frame, `cursor_graph`; "Is your issue
    resolved?" in a called feedback graph gates nothing). A question that is not the top
    frame's cursor, or whose graph is not loaded, counts as gating (the safe side)."""
    question = run.pending
    if question is None or question.node_type != CONFIRM:
        return False
    graph = graphs.get(run.cursor_graph or run.graph)
    if graph is None or run.cursor != question.node_id:
        return True
    return confirmation_gates_write(graph, question.node_id)
