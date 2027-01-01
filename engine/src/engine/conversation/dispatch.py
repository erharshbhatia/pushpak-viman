"""Carries out a turn's `Plan`: the only caller of `GraphRuntime` for turns.

Records run first (objectives recorded, details amended, the agenda changed), then the one
primary action: start, resume, deliver, cancel, pass a request for a person, or a reply the
conversation gives itself (re-ask, menu, clarify, the conversation's own yes/no question).
Every start is for an objective, through `Objectives`, with the inputs
`StartInputs` fills. Replies about work always come from the graph; nothing here
states an outcome.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from engine.conversation import agenda
from engine.conversation.customer_context import CustomerContextFetch
from engine.conversation.followup import FollowUp
from engine.conversation.lines import (
    ConfiguredLines,
    Goal,
    LineAsk,
    LineKind,
    LinePhraser,
    LineRecord,
    LineRequest,
    Worded,
    configured,
    goal_of,
)
from engine.conversation.messages import ConversationMessages
from engine.conversation.objectives import Objective, Objectives, ObjectiveSet
from engine.conversation.placed_carry import CarryScope
from engine.conversation.placed_keep import offered_once
from engine.conversation.placement import KeptAnswer, PlacementRecord
from engine.conversation.plan import (
    ANSWERING_RULES,
    TO_VERIFY_RULE,
    UNFIT_RULE,
    Back,
    Cancel,
    CannotHelp,
    Clarify,
    Close,
    ConfirmRepeat,
    Decline,
    Deliver,
    DropObjective,
    EndObjective,
    EnqueueObjective,
    Help,
    Jump,
    LanguageChange,
    Menu,
    MenuLead,
    PassHumanRequest,
    PauseAndStart,
    PersonUnavailable,
    Plan,
    PostToAgent,
    PostToTeam,
    Reask,
    Record,
    RecordObjective,
    Replace,
    Resume,
    Retry,
    Start,
    StartEmergency,
    StartObjective,
    StartVoiceHandoff,
    UpdateDetails,
)
from engine.conversation.reading import Request
from engine.conversation.replies import Replies
from engine.conversation.start_inputs import NO_FILL, StartFill, StartInputs
from engine.conversation.value_reading import MASK_KEEP
from engine.conversation.views import OpenTraversal
from engine.domain.case import CaseId
from engine.domain.clock import Clock
from engine.domain.conversation import (
    MAX_PERSON_REQUESTED,
    AskingKind,
    ConversationId,
    ConversationQuestion,
    ConversationState,
)
from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.language import LANGUAGE_LABELS
from engine.domain.outcome import Handoff
from engine.domain.placement import PlacedAnswer
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.expr.functions import mask
from engine.observability.logging import get_logger
from engine.observability.tracing import (
    Attribute,
    NoOpTracer,
    SpanHandle,
    SpanKind,
    SpanSpec,
    Tracer,
)
from engine.response.composer_types import OutboundMessage
from engine.routing.catalog import IntentEntry
from engine.routing.router import Router
from engine.runtime.port import (
    PENDING_QUESTION,
    PREVIOUS_QUESTION,
    AlreadyOpen,
    GraphRuntime,
    HumanRequestNotAllowed,
    JumpRefused,
    Started,
    TraversalBusy,
    TraversalNotFound,
)
from engine.runtime.start_inputs import StartInputRejected
from engine.settings import LINES_TIMEOUT_S

log = get_logger(__name__)

HAZARD_BUTTON = "hazard"
"""The reserved button id the emergency graph starts with when the emergency button was
tapped (graph-format §5.1: a graph reads it through `turn.button`)."""


@dataclass(kw_only=True)
class Draft:
    """A conversation line in `TurnProgress.messages` not worded yet: `message` starts with
    `ask.fallback`, which the wording replaces. `asking`: the conversation's question it asks
    (the worded text is kept on it, so a re-ask shows the same words)."""

    message: OutboundMessage
    ask: LineAsk
    asking: ConversationQuestion | None = None


@dataclass(kw_only=True)
class TurnProgress:
    """What one turn has done so far: the state being built and the reply collected."""

    state: ConversationState
    open: dict[TraversalId, OpenTraversal]
    """Live runs of the agenda's objectives."""
    objectives: ObjectiveSet
    customer_fetch: CustomerContextFetch = field(default_factory=CustomerContextFetch)
    messages: list[OutboundMessage] = field(default_factory=list)
    touched: TraversalId | None = None
    """The run the turn was dispatched to (for the turn record)."""
    started: dict[TraversalId, CaseId] = field(default_factory=dict)
    """Objectives of runs this turn started (not in `open` until they are loaded)."""
    recorded: dict[CaseId, Objective] = field(default_factory=dict)
    """Objectives this turn recorded."""
    start_inputs: dict[str, JsonValue] = field(default_factory=dict)
    menu_shown: bool = False
    """The reply shows the catalog menu (counted in `ConversationState.menu_turns`)."""
    posted: bool = True
    """False when a turn planned for a person's or the team's task could not be appended to
    it (the task was released meanwhile): the reply must not say it reached them."""
    led: int = 0
    """Messages written ahead of a run this turn (`Dispatcher._say_now`): numbers their keys."""
    drafts: list[Draft] = field(default_factory=list)
    """Conversation lines said this turn and not worded yet."""
    lines: list[LineRecord] = field(default_factory=list)
    """How each line of this turn was worded (stored with the turn's understanding)."""
    kept: list[str] = field(default_factory=list)
    """Intents of the requests this turn's plan kept for after (`RecordObjective`): the start
    line covers them; taken by the first start acknowledgement."""
    lane: CaseId | None = None
    """The objective this turn put in the background lane; its run starts once
    the plan's action is done (`Dispatcher._lanes`)."""
    handed_over: CaseId | None = None
    """The background objective that took the front seat this turn because the
    front one ended (`FollowUp.finish`); it is handed over once the action is done."""
    route: dict[str, Attribute] = field(default_factory=dict)
    """What dispatch did with the plan, for the route span: ids, names and categories only,
    never customer text or values."""

    def say(
        self, ask: LineAsk, message: OutboundMessage, asking: ConversationQuestion | None = None
    ) -> None:
        """Add a conversation line (its configured fallback now; worded before it is sent)."""
        self.messages.append(message)
        self.drafts.append(Draft(message=message, ask=ask, asking=asking))

    def case_of(self, tid: TraversalId) -> CaseId | None:
        """The objective `tid` runs for, when this turn knows it."""
        traversal = self.open.get(tid)
        if traversal is not None and traversal.case_id is not None:
            return traversal.case_id
        return self.started.get(tid)

    def objective(self, objective: UUID | None) -> Objective | None:
        if objective is None:
            return None
        if objective in self.recorded:
            return self.recorded[CaseId(objective)]
        known = self.objectives
        every = (
            *((known.active,) if known.active is not None else ()),
            *((known.background,) if known.background is not None else ()),
            *known.paused,
            *known.queued,
            *known.recent,
        )
        return next((o for o in every if o.id == objective), None)


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchScope:
    conversation_id: ConversationId
    channel: str
    turn: Turn
    voice_call_id: str | None = None
    request: Request | None = None
    """The reading's first request (the one a `Start` serves), for `StartInputs.fill`."""
    placement: PlacementRecord | None = None
    """The answers the placement reading kept this turn."""
    lane_placement: PlacementRecord | None = None
    """The answers kept for the request that starts in the background."""
    worded: bool = False
    """A model read this turn's message: the conversation's lines are worded by a model. False (a
    tap, no model answered): only the lines about another request are worded; the others are the
    configured lines, with no model call."""
    tone: tuple[str, ...] = ()
    """How those lines should sound (wording only)."""
    more_requests: bool = False
    """The reading found more requests than it keeps (`Reading.more_requests`): the start line
    says the customer can ask for the rest once these are done."""
    offer: "HeldOffer | None" = None
    """Values given earlier offered at the held question of the background run
    brought to the front (`GivenOffer.at_question`, bound to this turn by `HandleTurn`)."""


type HeldOffer = Callable[[OpenTraversal], Awaitable[PlacementRecord | None]]
"""Values given earlier, placed for the workflow of a run brought to the front
(`offered_at` names its pending question when that is offered one); None: nothing fits."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecialGraphs:
    emergency: str
    """`id@version` the emergency starts."""
    handoff: str | None = None
    """The legacy pinned handoff graph, kept out of the menu."""
    voice_handoff: str | None = None
    """The pinned graph for a caller who explicitly asks for a person."""


class LeadWriter(Protocol):
    """Writes the conversation's own lines of a turn before a run takes the turn:
    outbound turns and outbox rows in a unit of work of their own, keyed by each message's
    `delivery_key`, so the save at the end of the turn finds them and adds nothing."""

    async def write_lead(
        self, conversation_id: ConversationId, channel: str, messages: Sequence[OutboundMessage]
    ) -> None: ...


REASKING = (Reask, PersonUnavailable, Help, CannotHelp, Decline)
"""Actions that show the pending question again (the conversation's own one stays pending)."""
KEEPS_ASKING = (*REASKING, PostToTeam)
"""Actions that leave the conversation's own question pending."""


class Dispatcher:
    def __init__(
        self,
        *,
        runtime: GraphRuntime,
        router: Router,
        replies: Replies,
        followup: FollowUp,
        objectives: Objectives,
        start_inputs: StartInputs,
        clock: Clock,
        special: SpecialGraphs,
        lead: LeadWriter,
        tenant_id: str = "",
        lines: LinePhraser | None = None,
        internal: Callable[[], frozenset[str]] = frozenset,
        lines_timeout_s: float = LINES_TIMEOUT_S,
        placed_max_age: timedelta = timedelta(hours=1),
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._lead = lead
        self._tenant_id = tenant_id
        self._lines = lines if lines is not None else ConfiguredLines()
        self._internal = internal
        self._lines_timeout_s = lines_timeout_s
        self._placed_max_age = placed_max_age
        self._runtime = runtime
        self._router = router
        self._replies = replies
        self._followup = followup
        self._objectives = objectives
        self._start_inputs = start_inputs
        self._clock = clock
        self._special = special

    async def run(self, plan: Plan, scope: DispatchScope, progress: TurnProgress) -> None:
        """Carry out `plan`, inside one route span that records what was decided and done."""
        action = plan.action
        spec = SpanSpec(
            kind=SpanKind.ROUTE,
            name="route",
            metadata={
                "rule": plan.rule,
                "action": action.kind,
                "intent": getattr(action, "intent", None),
                "records": ",".join(record.kind for record in plan.records) or None,
            },
        )
        with self._tracer.span(spec) as span:
            try:
                await self._run(plan, scope, progress)
                await self._word(scope, progress)
            finally:
                _close_route(span, progress)

    async def _run(self, plan: Plan, scope: DispatchScope, progress: TurnProgress) -> None:
        if plan.rule == TO_VERIFY_RULE:
            # A typed yes to a gated write that nobody checked never reaches the run.
            raise ValueError("a consent to be verified reached dispatch unchecked")
        if isinstance(plan.action, Deliver) and plan.action.to_check:
            # An option answer naming no option is checked first.
            raise ValueError("an option answer to be checked reached dispatch unchecked")
        action = plan.action
        if isinstance(action, LanguageChange):
            self._change_language(action, progress)
            return
        if plan.language is not None:
            self._say_language(plan.language, progress)
        previous = progress.state.asking
        if plan.rule in ANSWERING_RULES or not isinstance(action, KEEPS_ASKING):
            progress.state = progress.state.model_copy(update={"asking": None})
        for record in plan.records:
            await self._record(record, scope, progress)
        placement = scope.placement
        if placement is not None and placement.objective is not None:
            await self._keep_placed(CaseId(placement.objective), placement, scope)
        match action:
            case StartEmergency(source=source):
                await self._emergency(source == "button", scope, progress)
            case StartVoiceHandoff(route=route):
                await self._voice_handoff(route, scope, progress)
            case PostToAgent() | PostToTeam() if not progress.posted:
                # Truthfulness: nobody received the message, so nothing says a person
                # or the team has it; what is pending (or the menu) is shown, as a re-ask does.
                progress.route.update(outcome="post_missed", traversal_id=str(action.traversal_id))
                self._reask(progress)
            case PostToAgent():
                progress.touched = TraversalId(action.traversal_id)
                progress.route["outcome"] = "posted_to_agent"
                progress.messages.append(self._replies.plain(self._replies.text.agent_owned))
            case PostToTeam():
                self._with_team(action, progress)
            case Deliver():
                await self._deliver(action, scope, progress)
            case Reask(stale=stale, emergency=emergency, noted=noted, by_button=by_button):
                if action.greeted:
                    progress.messages.append(self._replies.plain(self._replies.text.greeting_back))
                if by_button:
                    progress.messages.append(
                        self._replies.plain(self._replies.text.confirm_by_button)
                    )
                if stale:
                    progress.messages.append(self._replies.plain(self._replies.text.stale_button))
                if emergency:
                    progress.messages.append(self._replies.plain(self._replies.text.not_understood))
                if noted:
                    goals = self._noted(plan.records)
                    first = goals[0] if goals else None
                    self._line(progress, LineKind.NOTED, first, also=goals[1:])
                    progress.kept.clear()  # this line covers them
                if action.already_noted is not None:
                    goal = self._followup.goal(action.already_noted)
                    self._line(progress, LineKind.ALREADY_NOTED, goal)
                if action.on_it:
                    self._line(progress, LineKind.STILL_NEEDED, self._on_it(progress))
                if action.answer_needed:
                    progress.messages.append(self._replies.plain(self._replies.text.answer_needed))
                self._reask(progress, emergency=emergency)
            case PersonUnavailable():
                progress.messages.append(self._replies.plain(self._replies.text.person_unavailable))
                self._reask(progress, menu=False)
            case Help():
                progress.messages.append(self._menu_message(progress, text=self._replies.text.help))
                self._reask(progress, menu=False)
            case CannotHelp(again=again):
                progress.messages.append(self._replies.plain(self._replies.text.cannot_help))
                self._reask(progress, menu_text=self._replies.text.menu_again if again else None)
            case Decline(reply=reply, again=again):
                progress.messages.append(
                    self._replies.plain(reply or self._replies.text.cannot_help)
                )
                self._reask(progress, menu_text=self._replies.text.menu_again if again else None)
            case Close():
                progress.messages.append(
                    OutboundMessage(text=self._replies.text.closing, end_call=True)
                )
            case PassHumanRequest(traversal_id=tid):
                await self._pass_human_request(TraversalId(tid), scope, progress)
            case Jump(traversal_id=tid, menu=menu):
                await self._jump(TraversalId(tid), menu, scope, progress)
            case Back(traversal_id=tid):
                await self._back(TraversalId(tid), scope, progress)
            case Cancel(traversal_id=tid):
                await self._cancel(TraversalId(tid), action, scope, progress)
            case Replace(traversal_id=tid):
                await self._replace(TraversalId(tid), action, scope, progress)
            case Resume(traversal_id=tid):
                await self._resume(TraversalId(tid), scope, progress)
            case Start(intent=intent, details=details):
                await self._start_new(intent, details, scope, progress)
            case PauseAndStart(intent=intent, details=details):
                await self._start_new(intent, details, scope, progress, switched=True)
            case (
                Retry(objective=objective, intent=intent, now=now)
                | StartObjective(objective=objective, intent=intent, now=now)
            ):
                await self._start_existing(CaseId(objective), intent, scope, progress, switched=now)
            case ConfirmRepeat():
                self._confirm_repeat(action, progress, previous)
            case Clarify(objectives=objectives, intents=intents):
                self._clarify(objectives, intents, progress)
            case Menu(lead=lead, person=person):
                text = self._menu_lead(lead, person=person)
                progress.messages.append(self._menu_message(progress, text=text))
        await self._lanes(scope, progress)
        asking = progress.state.asking
        if asking is not None and asking is previous and isinstance(action, REASKING):
            # The same question shown again in a row is counted.
            asking = asking.model_copy(update={"times_asked": asking.times_asked + 1})
            progress.state = progress.state.model_copy(update={"asking": asking})
        unclear = progress.state.unclear_turns + 1 if isinstance(action, Clarify) else 0
        # A menu the customer asked for (`help`) starts the count again.
        shown = progress.menu_shown and not isinstance(action, Help)
        menus = progress.state.menu_turns + 1 if shown else 0
        # Guard re-asks in a row; any other plan ends the run of them.
        unfit = progress.state.unfit_answers + 1 if plan.rule == UNFIT_RULE else 0
        progress.state = progress.state.model_copy(
            update={"unclear_turns": unclear, "menu_turns": menus, "unfit_answers": unfit}
        )

    # --- records ---------------------------------------------------------------------------

    async def _record(self, record: Record, scope: DispatchScope, progress: TurnProgress) -> None:
        state = progress.state
        match record:
            case RecordObjective(intent=intent, details=details, background=background):
                objective = await self._objectives.record(
                    intent,
                    details,
                    conversation_id=scope.conversation_id,
                    customer_ref=state.confirmed_ref,
                    turn=scope.turn.id,
                )
                progress.recorded[objective.id] = objective
                progress.kept.append(intent)
                if background:
                    placed, took = agenda.take_lane(state.objectives, objective.id)
                    if took:
                        progress.lane = objective.id
                else:
                    placed = agenda.enqueue(state.objectives, [objective.id])
                progress.state = state.model_copy(update={"objectives": placed})
            case UpdateDetails(objective=objective, values=values):
                amended = await self._objectives.amend(CaseId(objective), values)
                progress.recorded[amended.id] = amended
            case EnqueueObjective(objective=objective):
                queued = agenda.enqueue(state.objectives, [objective])
                progress.state = state.model_copy(update={"objectives": queued})
            case DropObjective(objective=objective):
                remaining, _ = agenda.finish(
                    state.objectives, objective, with_team=self._followup.with_team(progress)
                )
                progress.state = state.model_copy(update={"objectives": remaining})
            case EndObjective(objective=objective, traversal_id=run):
                await self._end_refused(objective, run, progress)

    async def _end_refused(self, objective: UUID, run: UUID | None, progress: TurnProgress) -> None:
        """End a paused or queued objective the customer refused,
        with no line (the active one carries on). Its run is cancelled through the runtime,
        so the objective's status follows its run and its pending question
        never expires into a closing line; a run with a write in flight is left alone. It
        leaves the agenda, and a pending offer to go back to it is withdrawn."""
        if run is not None:
            tid = TraversalId(run)
            traversal = progress.open.get(tid)
            if traversal is not None and traversal.has_write_in_flight:
                return
            try:
                await self._runtime.cancel(tid, "refused by the customer")
            except (TraversalBusy, TraversalNotFound) as error:
                log.warning(
                    "dispatch.end_refused_failed", traversal_id=str(tid), error=type(error).__name__
                )
                return
            progress.open.pop(tid, None)
        state = progress.state
        remaining, _ = agenda.finish(
            state.objectives, objective, with_team=self._followup.with_team(progress)
        )
        asking = state.asking
        if asking is not None and asking.objective == objective:
            asking = None
        progress.state = state.model_copy(update={"objectives": remaining, "asking": asking})

    def _noted(self, records: tuple[Record, ...]) -> tuple[Goal, ...]:
        """The requests kept for after, in the customer's order (one line covers them all)."""
        goals = (self._followup.goal(r.intent) for r in records if isinstance(r, RecordObjective))
        return tuple(g for g in goals if g is not None)

    def _on_it(self, progress: TurnProgress) -> Goal | None:
        """The active objective is already being worked on; its question still waits."""
        objective = progress.objective(progress.state.objectives.active)
        return self._followup.goal(objective.intent if objective is not None else None)

    def _line(
        self,
        progress: TurnProgress,
        kind: LineKind,
        goal: Goal | None,
        *,
        also: tuple[Goal, ...] = (),
    ) -> None:
        """A conversation line about a request: its plain configured text
        now (naming another request by its `about` phrase), worded about the
        customer's goal before it is sent."""
        text = self._replies.about_fallback(kind, goal, also) or getattr(
            self._replies.text, _TEXTS[kind]
        )
        ask = LineAsk(kind=kind, fallback=text, goal=goal, also=also)
        progress.say(ask, self._replies.plain(text))

    # --- actions ---------------------------------------------------------------------------

    async def _deliver(self, action: Deliver, scope: DispatchScope, progress: TurnProgress) -> None:
        tid = TraversalId(action.traversal_id)
        turn = Turn(
            id=scope.turn.id,
            text=action.text,
            button=action.button,
            attachments=scope.turn.attachments,
        )
        self._activate(tid, progress)
        await self._say_now(scope, progress)
        try:
            outcome = await self._runtime.deliver_turn(tid, turn)
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning(
                "dispatch.deliver_failed", traversal_id=str(tid), error=type(error).__name__
            )
            _failed(progress, "deliver_failed", error)
            self._reask(progress)
            return
        progress.route.setdefault("outcome", "delivered")
        progress.route["delivered"] = True
        await self._followup.after(tid, outcome, progress)

    async def _emergency(self, tapped: bool, scope: DispatchScope, progress: TurnProgress) -> None:
        """Safety preempts: a running emergency run gets the turn; else the
        pinned graph starts for a new objective, pausing the active one."""
        graph = self._special.emergency
        graph_id = graph.split("@", 1)[0]
        turn = (
            Turn(id=scope.turn.id, button=HAZARD_BUTTON)
            if tapped
            else Turn(id=scope.turn.id, text=scope.turn.text)
        )
        running = next((t for t in progress.open.values() if t.graph_id == graph_id), None)
        if running is not None:
            await self._deliver(
                Deliver(traversal_id=running.traversal_id, text=turn.text, button=turn.button),
                scope,
                progress,
            )
            return
        entries = self._router.catalog.for_graph(graph_id)
        intent = entries[0].intent if entries else graph_id
        objective = await self._objectives.record(
            intent,
            {},
            conversation_id=scope.conversation_id,
            customer_ref=progress.state.confirmed_ref,
            turn=scope.turn.id,
        )
        progress.recorded[objective.id] = objective
        await self._run_start(objective, graph, turn, scope, progress, entry=None)

    async def _voice_handoff(
        self, route: str | None, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        graph = self._special.voice_handoff
        if graph is None or scope.voice_call_id is None:
            raise ValueError("voice handoff requires a configured graph and a call ID")
        objective = await self._objectives.record(
            graph.split("@", 1)[0],
            {},
            conversation_id=scope.conversation_id,
            customer_ref=progress.state.confirmed_ref,
            turn=scope.turn.id,
        )
        progress.recorded[objective.id] = objective
        provenance = Provenance(source=FactSource.COMPUTED, observed_at=self._clock.now())
        inputs = {"voice_handoff_call_id": Fact(scope.voice_call_id, provenance)}
        if route is not None:
            inputs["voice_handoff_route"] = Fact(route, provenance)
        await self._run_start(
            objective,
            graph,
            scope.turn,
            scope,
            progress,
            entry=None,
            special_fill=StartFill(inputs=inputs),
        )

    async def _start_new(
        self,
        intent: str,
        details: Mapping[str, str],
        scope: DispatchScope,
        progress: TurnProgress,
        *,
        switched: bool = False,
        again: bool = False,
    ) -> None:
        """Every start of a new objective from a request. `switched`: the customer moved off
        something in progress for it; `again`: another request of a kind they already had
        (both shape the start acknowledgement; `again` also carries nothing from
        the request it replaced)."""
        entry = self._router.select(intent, channel=progress.state.contact.routing_channel())
        if entry is None:
            _failed(progress, "no_route")
            self._reask(progress)
            return
        objective = await self._objectives.record(
            intent,
            dict(details),
            conversation_id=scope.conversation_id,
            customer_ref=progress.state.confirmed_ref,
            turn=scope.turn.id,
        )
        progress.recorded[objective.id] = objective
        placement = scope.placement
        if placement is not None and placement.intent == intent and placement.objective is None:
            await self._keep_placed(objective.id, placement, scope)
        await self._run_start(
            objective,
            entry.graph,
            scope.turn,
            scope,
            progress,
            entry=entry,
            switched=switched,
            again=again,
        )

    async def _keep_placed(
        self, objective: CaseId, placement: PlacementRecord, scope: DispatchScope
    ) -> None:
        """Keep the placement's answers on the objective: the masked label (logs and the visit
        audit only) and the keep-or-change question for free text."""
        text = self._replies.text
        now = self._clock.now()
        await self._objectives.place(
            objective,
            [
                PlacedAnswer(
                    key=answer.key,
                    value=answer.value,
                    observed_at=now,
                    max_age=self._placed_max_age,
                    label=answer.label,
                    confirm=_placed_confirm(text, answer),
                    jump=answer.key == placement.jump,
                    turn=str(scope.turn.id),
                    given=offered_once(placement, answer),
                )
                for answer in placement.answers
            ],
        )

    async def _start_existing(
        self,
        objective_id: CaseId,
        intent: str,
        scope: DispatchScope,
        progress: TurnProgress,
        *,
        switched: bool = False,
    ) -> None:
        """A new run of an objective (a retry, or one queued without a run)."""
        entry = self._router.select(intent, channel=progress.state.contact.routing_channel())
        objective = progress.objective(objective_id)
        if entry is None or objective is None:
            _failed(progress, "no_route" if entry is None else "objective_not_found")
            self._reask(progress)
            return
        await self._run_start(
            objective, entry.graph, scope.turn, scope, progress, entry=entry, switched=switched
        )

    async def _run_start(
        self,
        objective: Objective,
        graph: str,
        turn: Turn,
        scope: DispatchScope,
        progress: TurnProgress,
        *,
        entry: IntentEntry | None,
        switched: bool = False,
        again: bool = False,
        acknowledge: bool = True,
        special_fill: StartFill = NO_FILL,
    ) -> None:
        """A new request (an intent with no live run; not the emergency, where
        safety speaks first) is acknowledged before its first question; the line is worded
        while the start inputs are filled, and written before the run speaks. Not
        `acknowledge`: a line already said covers it (the start line or the hand-over line)."""
        if acknowledge and entry is not None and objective.live_run is None:
            progress.say(
                *self._acknowledgement(entry, scope, progress, switched=switched, again=again)
            )
        filling = (
            self._start_inputs.fill(
                entry=entry,
                request=scope.request,
                objective=objective,
                state=progress.state,
                turn=scope.turn,
                conversation_id=scope.conversation_id,
                now=self._clock.now(),
            )
            if entry is not None
            else _configured_fill(special_fill)
        )
        fill, _ = await asyncio.gather(filling, self._word(scope, progress))
        progress.start_inputs = dict(fill.audit)
        await self._say_now(scope, progress)
        progress.route["graph"] = graph
        result = await self._start(objective, graph, turn, scope, fill, progress, again=again)
        if isinstance(result, AlreadyOpen):
            progress.route["already_open"] = True
            if progress.start_inputs:
                # The open run keeps its own values; the fill is recorded, not used.
                progress.start_inputs = {
                    **_dropped(progress.start_inputs, None),
                    "ignored": "ALREADY_OPEN",
                }
            await self._resume(result.traversal_id, scope, progress)
            return
        _log_filled(graph, progress.start_inputs)
        progress.route["outcome"] = "started"
        progress.touched = result.traversal_id
        progress.started[result.traversal_id] = objective.id
        progress.state = progress.state.model_copy(
            update={"objectives": agenda.activate(progress.state.objectives, objective.id)}
        )
        await self._followup.after(result.traversal_id, result.outcome, progress)

    async def _start(
        self,
        objective: Objective,
        graph: str,
        turn: Turn,
        scope: DispatchScope,
        fill: StartFill,
        progress: TurnProgress,
        *,
        again: bool = False,
    ) -> Started | AlreadyOpen:
        """Always through `start`: a replayed batch gets its saved outcome back; an objective with a
        live run answers `AlreadyOpen` and is resumed. Inputs the runtime refuses are a fill bug:
        the run starts with the others, or with none if those are refused too; the audit moves the
        refused ones to `dropped`. The placed answers of an ended earlier request of the same
        workflow are carried, but never to another one of its kind (`again`): the customer moved
        away from what that request was about."""
        inputs = dict(fill.inputs)
        carry = None if again else CarryScope(confirmed=progress.state.confirmed_customer)
        for _ in range(2):
            try:
                return await self._objectives.start(
                    objective.id,
                    graph,
                    turn=turn,
                    conversation_id=scope.conversation_id,
                    inputs=inputs,
                    carry=carry,
                )
            except StartInputRejected as rejected:
                if not inputs:
                    raise
                problems = {slot: str(problem) for slot, problem in rejected.problems.items()}
                log.warning("start_inputs.rejected", graph=rejected.graph, problems=problems)
                refused = set(problems) or set(inputs)
                # Slot names only: a problem's text may quote the refused value.
                earlier_slots = progress.route.get("start_inputs.rejected")
                slots = {*(earlier_slots.split(",") if isinstance(earlier_slots, str) else ())}
                progress.route["start_inputs.rejected"] = ",".join(sorted(slots | refused))
                progress.route["failure"] = "start_inputs_rejected"
                inputs = {slot: fact for slot, fact in inputs.items() if slot not in refused}
                earlier = progress.start_inputs.get("refused_at_start")
                progress.start_inputs = {
                    **_dropped(progress.start_inputs, refused),
                    "refused_at_start": {
                        **(earlier if isinstance(earlier, dict) else {}),
                        **{slot: problems.get(slot, "REFUSED") for slot in refused},
                    },
                }
                if not inputs:
                    break
        progress.start_inputs = _dropped(progress.start_inputs, None)
        return await self._objectives.start(
            objective.id, graph, turn=turn, conversation_id=scope.conversation_id, carry=carry
        )

    # --- two lanes ------------------------------------------------------------

    async def _lanes(self, scope: DispatchScope, progress: TurnProgress) -> None:
        """After the plan's action: a background objective that took the front seat is handed
        over; the objective this turn put in the lane is started. In the lane it
        runs in the background; when the front one ended in this same turn, or nothing is in
        front after all, it runs in front, under the line already said."""
        lane, progress.lane = progress.lane, None
        handed, progress.handed_over = progress.handed_over, None
        touched = progress.touched
        try:
            await self._lane_runs(lane, handed, scope, progress)
        finally:
            # The turn record names the run the message went to, not the one brought forward.
            progress.touched = touched if touched is not None else progress.touched

    async def _lane_runs(
        self,
        lane: CaseId | None,
        handed: CaseId | None,
        scope: DispatchScope,
        progress: TurnProgress,
    ) -> None:
        if handed is not None and handed != lane:
            await self._hand_over(handed, scope, progress)
        if lane is None:
            return
        objectives = progress.state.objectives
        objective = progress.objective(lane)
        channel = progress.state.contact.routing_channel()
        entry = (
            self._router.select(objective.intent, channel=channel)
            if objective is not None and objective.intent
            else None
        )
        if objective is None or entry is None:
            # Failure case: the request waits in the queue as a request kept for after.
            progress.state = progress.state.model_copy(
                update={"objectives": agenda.release(objectives, lane, queue=True)}
            )
            return
        placed = scope.lane_placement
        if placed is not None and placed.intent == objective.intent and placed.answers:
            await self._keep_placed(objective.id, placed, scope)
        if objectives.active is None and objectives.background == lane:
            progress.state = progress.state.model_copy(
                update={"objectives": agenda.activate(objectives, lane)}
            )
            objectives = progress.state.objectives
        if objectives.active == lane:
            if handed == lane and objective.intent in progress.kept:
                # No line of this turn named it yet (an answer beside it): the hand-over does.
                progress.kept.remove(objective.intent)
                self._followup.hand_over(objective.intent, progress)
            await self._run_start(
                objective,
                entry.graph,
                scope.turn,
                scope,
                progress,
                entry=entry,
                acknowledge=handed != lane,
            )
            return
        if objectives.background == lane:
            await self._background(objective, entry, scope, progress)

    async def _background(
        self, objective: Objective, entry: IntentEntry, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """Start the run in the background, straight after the front run (one writer per
        conversation: inside this turn, under its lease; the run has its own traversal lease).
        What it says before its first question goes out above the front question, which stays
        the last message; its question is held. A replayed turn gets the
        saved outcome back, or finds the run already open and shows nothing."""
        tail = 1 if self._question_pending(progress) else 0
        await self._say_now(scope, progress, keep=tail)
        front_audit = progress.start_inputs
        fill = await self._start_inputs.fill(
            entry=entry,
            request=None,
            objective=objective,
            state=progress.state,
            turn=scope.turn,
            conversation_id=scope.conversation_id,
            now=self._clock.now(),
        )
        progress.start_inputs = dict(fill.audit)
        result = await self._start(objective, entry.graph, scope.turn, scope, fill, progress)
        background_audit, progress.start_inputs = progress.start_inputs, front_audit
        if background_audit:
            progress.start_inputs = {**front_audit, "background": background_audit}
        if isinstance(result, AlreadyOpen):
            view = progress.open.get(result.traversal_id) or await self._followup.load(
                result.traversal_id
            )
            if view is not None:
                progress.open[result.traversal_id] = view
            return
        progress.started[result.traversal_id] = objective.id
        shown = await self._followup.aside(
            result.traversal_id, result.outcome, progress, held_key=f"{scope.turn.id}:held"
        )
        at = len(progress.messages) - tail
        progress.messages[at:at] = shown

    async def _hand_over(
        self, objective_id: CaseId, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """The front objective ended and the background one took its
        seat, with no "shall we?". The model-worded hand-over line names it; values given
        earlier are kept for every question of its workflow they fit (it started before they
        were given); then its held question: offering such a value keep-or-change, else
        asked again as it was held. A run at a wait gets its truthful status."""
        objective = progress.objective(objective_id)
        intent = objective.intent if objective is not None else None
        run = next((t for t in progress.open.values() if t.case_id == objective_id), None)
        if run is None and objective is not None and objective.live_run is not None:
            run = await self._followup.load(objective.live_run)
            if run is not None:
                progress.open[run.traversal_id] = run
        self._followup.hand_over(intent, progress)
        if run is not None and objective is not None and await self._quiet(run, scope):
            await self._restart(run, objective, scope, progress)
            return
        if run is None:
            channel = progress.state.contact.routing_channel()
            entry = self._router.select(intent, channel=channel) if intent else None
            if objective is None or entry is None:
                self._reask(progress)
                return
            await self._run_start(
                objective, entry.graph, scope.turn, scope, progress, entry=entry, acknowledge=False
            )
            return
        progress.touched = run.traversal_id
        offered = await scope.offer(run) if scope.offer is not None else None
        if offered is not None:
            # Kept for every question a value given earlier fits (a later one offers it too).
            await self._keep_placed(objective_id, offered, scope)
            if offered.offered_at is not None:
                await self._offer_given(run.traversal_id, False, scope, progress)
                return
        progress.messages.append(self._replies.reprompt(run, back=False))

    async def _quiet(self, run: OpenTraversal, scope: DispatchScope) -> bool:
        """The background run brought to the front waits at its first question
        and has said, written and asked nothing else (`quiet_run`)."""
        if run.pending is None or run.has_write_in_flight:
            return False
        return await self._followup.quiet(run.traversal_id, scope.turn.id)

    async def _restart(
        self,
        run: OpenTraversal,
        objective: Objective,
        scope: DispatchScope,
        progress: TurnProgress,
    ) -> None:
        """A quiet background run started before the
        conversation knew what it knows now (the account the customer confirmed, values they
        gave), and an open run never takes new start inputs. It is ended without a
        word and its objective started again in this turn, under the hand-over line already
        said: the start fill reads what is known now, and values given earlier are kept for
        its questions first, so the new run's question offers them itself. Busy or gone, or
        no route for it any more: the held question is asked as before."""
        channel = progress.state.contact.routing_channel()
        entry = self._router.select(objective.intent, channel=channel) if objective.intent else None
        if entry is None:
            progress.touched = run.traversal_id
            progress.messages.append(self._replies.reprompt(run, back=False))
            return
        stored = await self._followup.stored_confirmation(scope.conversation_id)
        if stored is not None and stored != progress.state.confirmed_customer:
            # Confirmed earlier in this turn (the front request's own write): the offer and
            # the fill use it.
            progress.state = progress.state.model_copy(update={"confirmed_customer": stored})
        offered = await scope.offer(run) if scope.offer is not None else None
        try:
            await self._runtime.cancel(run.traversal_id, "restarted at hand-over")
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning(
                "dispatch.restart_failed",
                traversal_id=str(run.traversal_id),
                error=type(error).__name__,
            )
            progress.touched = run.traversal_id
            progress.messages.append(self._replies.reprompt(run, back=False))
            return
        log.info("dispatch.background_restarted", traversal_id=str(run.traversal_id))
        progress.open.pop(run.traversal_id, None)
        if offered is not None:
            await self._keep_placed(objective.id, offered, scope)
        await self._run_start(
            objective,
            entry.graph,
            scope.turn,
            replace(scope, request=None),
            progress,
            entry=entry,
            acknowledge=False,
        )

    def _question_pending(self, progress: TurnProgress) -> bool:
        """The turn's reply ends with a question the customer must answer (the conversation's
        own, or the front run's): it stays the last message."""
        if not progress.messages:
            return False
        if progress.state.asking is not None:
            return True
        active = progress.state.objectives.active
        run = next(
            (t for t in progress.open.values() if active is not None and t.case_id == active),
            None,
        )
        return (
            run is not None
            and run.pending is not None
            and run.status is not TraversalStatus.WAITING_HUMAN
        )

    async def _resume(self, tid: TraversalId, scope: DispatchScope, progress: TurnProgress) -> None:
        traversal = progress.open.get(tid) or await self._followup.load(tid)
        if traversal is None:
            progress.route["traversal_id"] = str(tid)
            _failed(progress, "resume_not_found")
            self._reask(progress)
            return
        progress.open[tid] = traversal
        progress.route["outcome"] = "resumed"
        objective = progress.case_of(tid)
        objectives = progress.state.objectives
        # A background run's question was held, never seen: bringing it forward is no return.
        returning = objective is None or objectives.active != objective
        returning = returning and (objective is None or objectives.background != objective)
        self._activate(tid, progress)
        if traversal.status is TraversalStatus.WAITING_HUMAN:
            # A run waiting for a person (an objective of this customer resumed from
            # another conversation) takes no turn; the customer is told it is with the team.
            self._team_line("with_team", self._followup.goal_of_run(tid, progress), progress)
            return
        placement = scope.placement
        if (
            traversal.pending is not None
            and placement is not None
            and placement.offered_at is not None
            and placement.objective is not None
            and placement.objective == objective
        ):
            await self._offer_given(tid, returning, scope, progress)
            return
        if traversal.pending is not None:
            message = self._replies.reprompt(traversal, back=returning)
            if returning:
                back = self._replies.text.back_to
                goal = self._followup.goal_of_run(tid, progress)
                progress.say(LineAsk(kind=LineKind.BACK_TO, fallback=back, goal=goal), message)
            else:
                progress.messages.append(message)
            return
        # A run at a wait has no question; the turn goes to its `turn` edge (or gets
        # the generic truthful status). The wait and its deadline stay.
        await self._deliver(Deliver(traversal_id=tid, text=scope.turn.text), scope, progress)

    async def _offer_given(
        self, tid: TraversalId, returning: bool, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """A value given earlier was placed for the
        question the run waits at (kept on its objective before this action); the run asks
        that question afresh, and the question itself offers the value keep-or-change
        (`placed_prefill`). Going back to a paused request says so first. Refused (the run
        no longer asks) or busy: the pending question is asked again."""
        if returning:
            back = self._replies.text.back_to
            goal = self._followup.goal_of_run(tid, progress)
            progress.say(
                LineAsk(kind=LineKind.BACK_TO, fallback=back, goal=goal), self._replies.plain(back)
            )
        await self._say_now(scope, progress)
        try:
            outcome = await self._runtime.jump(tid, scope.turn, PENDING_QUESTION)
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning(
                "dispatch.offer_given_failed", traversal_id=str(tid), error=type(error).__name__
            )
            self._reask(progress)
            return
        if isinstance(outcome, JumpRefused):
            log.info("dispatch.offer_given_refused", traversal_id=str(tid))
            self._reask(progress)
            return
        progress.touched = tid
        await self._followup.after(tid, outcome, progress)

    async def _jump(
        self, tid: TraversalId, menu: str, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """Move the run back to a menu it asked (the placement kept the option
        for it, so the menu takes it and the run walks on as authored). Refused (the run is no
        longer asking, or the menu is out of reach): the pending question is asked again."""
        if any(m.key == menu for m in await self._runtime.menus(tid)):
            # The customer changed an earlier answer; said before the run speaks
            # (only when the run can move back to it, so a refused jump says nothing new).
            progress.say(*self._changed(tid, menu, scope, progress))
        await self._say_now(scope, progress)
        try:
            outcome = await self._runtime.jump(tid, scope.turn, menu)
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning("dispatch.jump_failed", traversal_id=str(tid), error=type(error).__name__)
            self._reask(progress)
            return
        if isinstance(outcome, JumpRefused):
            log.info("dispatch.jump_refused", traversal_id=str(tid), menu=menu)
            self._reask(progress)
            return
        progress.touched = tid
        await self._followup.after(tid, outcome, progress)

    async def _back(self, tid: TraversalId, scope: DispatchScope, progress: TurnProgress) -> None:
        """Move the run back to the question it asked before the
        pending one. Refused (none, or behind a completed write) or busy: the menu, then the
        pending question again; the run is never cancelled."""
        await self._say_now(scope, progress)
        try:
            outcome = await self._runtime.jump(tid, scope.turn, PREVIOUS_QUESTION)
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning("dispatch.back_failed", traversal_id=str(tid), error=type(error).__name__)
            outcome = JumpRefused(tid)
        if isinstance(outcome, JumpRefused):
            log.info("dispatch.back_refused", traversal_id=str(tid))
            progress.messages.append(self._menu_message(progress))
            self._reask(progress, menu=False)
            return
        progress.touched = tid
        await self._followup.after(tid, outcome, progress)

    async def _pass_human_request(
        self, tid: TraversalId, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        await self._say_now(scope, progress)
        try:
            outcome = await self._runtime.request_human(tid, scope.turn)
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning(
                "dispatch.human_request_failed", traversal_id=str(tid), error=type(error).__name__
            )
            progress.route["traversal_id"] = str(tid)
            _failed(progress, "human_request_failed", error)
            self._reask(progress)
            return
        if isinstance(outcome, HumanRequestNotAllowed):
            log.info("dispatch.human_request_not_allowed", traversal_id=str(tid))
            progress.route.update(outcome="human_request_not_allowed", traversal_id=str(tid))
            progress.messages.append(self._replies.plain(self._replies.text.person_unavailable))
            self._reask(progress, menu=False)
            return
        progress.touched = tid
        progress.route["outcome"] = "human_requested"
        if isinstance(outcome, Handoff) and outcome.human_task_id is not None:
            # The customer asked to leave the bot, so the person owns the
            # chat at once, not only once someone picks the task up.
            requested = (*progress.state.person_requested, outcome.human_task_id)
            progress.state = progress.state.model_copy(
                update={"person_requested": requested[-MAX_PERSON_REQUESTED:]}
            )
        await self._followup.after(tid, outcome, progress)

    def _with_team(self, action: PostToTeam, progress: TurnProgress) -> None:
        """The turn went to the task (the manager posts it); say truthfully
        that the request is with the team and the customer can ask for something else, then
        show what is pending, if anything (another workflow's question, the conversation's)."""
        tid = TraversalId(action.traversal_id)
        progress.touched = tid
        progress.route["outcome"] = "posted_to_team"
        objective = progress.objective(action.objective)
        goal = (
            self._followup.goal(objective.intent)
            if objective is not None and objective.intent
            else self._followup.goal_of_run(tid, progress)
        )
        self._team_line(action.reply, goal, progress)
        self._reask(progress, menu=False)

    def _team_line(self, reply: str, goal: Goal | None, progress: TurnProgress) -> None:
        kind = {"person": LineKind.WITH_TEAM_PERSON, "stop": LineKind.WITH_TEAM_STOP}.get(
            reply, LineKind.WITH_TEAM
        )
        self._line(progress, kind, goal)

    async def _cancel(
        self, tid: TraversalId, action: Cancel, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """Stop the run. With `then` (a stop with a want, a pressed option that
        ends the run): no stop line, the new request starts at once and its acknowledgement
        (`switched`) is what the customer hears. Otherwise (a plain stop, a refusal, declining
        to go back to it): the plain stop line, then the menu to choose what to do instead
        when nothing else is up next. No line names the workflow."""
        traversal = progress.open.get(tid)
        if traversal is not None and traversal.has_write_in_flight:
            progress.route.update(outcome="cancel_refused", traversal_id=str(tid))
            self._refuse_cancel(tid, progress)
            return
        goal = self._followup.goal_of_run(tid, progress)
        try:
            await self._runtime.cancel(tid, "customer request")
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning("dispatch.cancel_failed", traversal_id=str(tid), error=type(error).__name__)
            progress.route["traversal_id"] = str(tid)
            _failed(progress, "cancel_failed", error)
            self._reask(progress)
            return
        progress.touched = tid
        progress.route["outcome"] = "cancelled"
        objective = progress.case_of(tid)
        progress.open.pop(tid, None)
        if action.then is not None:
            self._followup.finish(objective, progress, ask_next=False)
            await self._start_new(
                action.then.intent, action.then.details, scope, progress, switched=True
            )
            return
        self._line(progress, LineKind.STOPPED, goal)
        self._followup.finish(objective, progress)
        if progress.state.asking is None and progress.state.objectives.active is None:
            text = self._replies.text.menu_instead
            progress.messages.append(self._menu_message(progress, text=text))

    async def _replace(
        self, tid: TraversalId, action: Replace, scope: DispatchScope, progress: TurnProgress
    ) -> None:
        """End the run without a stop line (the customer did not ask to stop)
        and start a new objective of the same intent through the ordinary start path. A write
        in flight refuses it as it refuses a stop. Cancel is idempotent, so a replayed turn
        starts once (the start itself is keyed by the turn). The ended objective is CLOSED
        through its run and stays recallable like any finished one."""
        traversal = progress.open.get(tid)
        if traversal is not None and traversal.has_write_in_flight:
            self._refuse_cancel(tid, progress)
            return
        try:
            await self._runtime.cancel(tid, "replaced by a new request")
        except (TraversalBusy, TraversalNotFound) as error:
            log.warning(
                "dispatch.replace_failed", traversal_id=str(tid), error=type(error).__name__
            )
            self._reask(progress)
            return
        progress.touched = tid
        objective = progress.case_of(tid)
        progress.open.pop(tid, None)
        self._followup.finish(objective, progress, ask_next=False)
        await self._start_new(
            action.start.intent, action.start.details, scope, progress, switched=True, again=True
        )

    def _refuse_cancel(self, tid: TraversalId, progress: TurnProgress) -> None:
        self._line(progress, LineKind.CANNOT_STOP, self._followup.goal_of_run(tid, progress))

    def _confirm_repeat(
        self,
        action: ConfirmRepeat,
        progress: TurnProgress,
        previous: ConversationQuestion | None,
    ) -> None:
        """`previous`: the conversation's question pending before this turn. Asked again
        about the same objective, the count of asks in a row goes on."""
        times = 1
        worded: str | None = None
        if previous is not None and previous.objective == action.objective:
            times = previous.times_asked + 1
            worded = previous.text  # asked again in the same words
        asking = ConversationQuestion(
            kind=AskingKind.REPEAT_OPEN,
            objective=action.objective,
            intent=action.intent,
            title=self._followup.intent_title(action.intent),
            run=action.run,
            now=action.now,
            asked_at=self._clock.now(),
            times_asked=times,
            text=worded,
        )
        progress.state = progress.state.model_copy(update={"asking": asking})
        message = self._replies.ask(asking)
        if worded is not None:
            progress.messages.append(message)
            return
        goal = self._followup.goal(action.intent)
        ask = LineAsk(kind=LineKind.REPEAT_OPEN, fallback=message.text, goal=goal)
        progress.say(ask, message, asking)

    def _clarify(
        self, objectives: tuple[UUID, ...], intents: tuple[str, ...], progress: TurnProgress
    ) -> None:
        channel = progress.state.contact.routing_channel()
        topics = []
        for objective_id in objectives:
            objective = progress.objective(objective_id)
            label = self._followup.choice_label(objective.intent) if objective else None
            if objective is not None and label:
                topics.append((objective.id, label))
        selected = (self._router.select(i, channel=channel) for i in intents)
        entries = [e for e in selected if e is not None and e.label]
        if not topics and not entries:
            progress.messages.append(self._menu_message(progress))
            return
        progress.messages.append(self._replies.clarify(topics, entries))

    # --- helpers ---------------------------------------------------------------------------

    def _acknowledgement(
        self,
        entry: IntentEntry,
        scope: DispatchScope,
        progress: TurnProgress,
        *,
        switched: bool,
        again: bool,
    ) -> tuple[LineAsk, OutboundMessage]:
        """What code verified from the message for this request (masked), and the
        configured line for when no model words it. The requests this plan kept
        for after (`also`) and a message with more requests than are kept (`more`) are covered
        by this one line; the first start of the turn takes them."""
        understood: list[str] = []
        placement = scope.placement
        if (
            placement is not None
            and placement.trigger == "start"
            and placement.intent == entry.intent
        ):
            # A value given earlier in the chat is offered next (keep or change), so it is
            # not understood from this message and the line must not say it is used.
            understood.extend(
                answer.label
                for answer in placement.answers
                if answer.label and answer.origin == "message"
            )
        request = scope.request
        if request is not None and request.intent == entry.intent:
            understood.extend(
                str(mask(value, MASK_KEEP))
                for name, value in request.details.items()
                if name in entry.accepts and isinstance(value, str) and value
            )
        kept, progress.kept = progress.kept, []
        goals = (self._followup.goal(i) for i in dict.fromkeys(kept) if i != entry.intent)
        also = tuple(g for g in goals if g is not None)
        more = scope.more_requests
        text = self._replies.about_fallback(LineKind.START, None, also, more=more)
        ask = LineAsk(
            kind=LineKind.START,
            fallback=text or self._replies.text.starting,
            goal=goal_of(entry),
            understood=tuple(dict.fromkeys(understood)),
            switched=switched,
            again=again,
            also=also,
            more=more,
        )
        return ask, self._replies.plain(ask.fallback)

    def _changed(
        self, tid: TraversalId, menu: str, scope: DispatchScope, progress: TurnProgress
    ) -> tuple[LineAsk, OutboundMessage]:
        """The acknowledgement of a jump back: the customer changed an earlier
        answer of the request in progress. `understood` is the answer the placement kept for
        that question (its label); the goal is the run's."""
        placement = scope.placement
        answers = placement.answers if placement is not None else []
        text = self._replies.text.changed
        ask = LineAsk(
            kind=LineKind.CHANGED,
            fallback=text,
            goal=self._followup.goal_of_run(tid, progress),
            understood=tuple(dict.fromkeys(a.label for a in answers if a.key == menu and a.label)),
        )
        return ask, self._replies.plain(text)

    async def _word(self, scope: DispatchScope, progress: TurnProgress) -> None:
        """Word the lines said so far in one call; a line that fails a check keeps its
        fallback. When no model read the message (a tap), only lines about another request are
        worded by a model; the others keep their
        configured lines with no model call."""
        drafts, progress.drafts = progress.drafts, []
        if not drafts:
            return
        by_model = [d for d in drafts if scope.worded or d.ask.about_others]
        plain = [d for d in drafts if not (scope.worded or d.ask.about_others)]

        def request(of: list[Draft], internal: frozenset[str]) -> LineRequest:
            return LineRequest(
                tenant_id=self._tenant_id,
                conversation_id=scope.conversation_id,
                turn_id=scope.turn.id,
                message=scope.turn.text or "",
                lines=tuple(d.ask for d in of),
                internal=internal,
                timeout_s=self._lines_timeout_s,
                tone=scope.tone,
            )

        worded = (
            await self._lines.word(request(by_model, self._internal()))
            if by_model
            else Worded(texts=(), records=())
        )
        kept = configured(request(plain, frozenset()))
        said = {
            id(d): (text, record)
            for of, done in ((by_model, worded), (plain, kept))
            for d, text, record in zip(of, done.texts, done.records, strict=True)
        }
        progress.lines.extend(said[id(d)][1] for d in drafts)
        for draft in drafts:
            text = said[id(draft)][0]
            fallback = draft.ask.fallback
            if text == fallback or not draft.message.text.startswith(fallback):
                continue
            index = next((i for i, m in enumerate(progress.messages) if m is draft.message), None)
            if index is None:
                continue
            rest = draft.message.text[len(fallback) :]
            progress.messages[index] = draft.message.model_copy(update={"text": text + rest})
            asking = progress.state.asking
            if draft.asking is not None and asking == draft.asking:
                progress.state = progress.state.model_copy(
                    update={"asking": asking.model_copy(update={"text": text})}
                )

    async def _say_now(
        self, scope: DispatchScope, progress: TurnProgress, *, keep: int = 0
    ) -> None:
        """What the conversation says before it hands the turn to a run reaches the
        customer before the run's first messages. Outbox rows go out in write order, and a
        run writes its messages at each visit checkpoint, before the turn's save;
        so the lines collected so far are written now. Each gets a key from the turn id and
        its place (`<turn>:lead:<n>`): a replayed plan writes nothing twice, and the save
        finds them by key and returns them first. The last `keep` messages (the front question
        before a background run speaks) are left for the save."""
        await self._word(scope, progress)
        written = len(progress.messages) - keep
        unsent = [i for i, m in enumerate(progress.messages[:written]) if m.delivery_key is None]
        if not unsent:
            return
        lead: list[OutboundMessage] = []
        for index in unsent:
            keyed = progress.messages[index].model_copy(
                update={"delivery_key": f"{scope.turn.id}:lead:{progress.led}"}
            )
            progress.led += 1
            progress.messages[index] = keyed
            lead.append(keyed)
        await self._lead.write_lead(scope.conversation_id, scope.channel, lead)

    def _activate(self, tid: TraversalId, progress: TurnProgress) -> None:
        """The run's objective becomes active (the active one, if another, is paused)."""
        progress.touched = tid
        objective = progress.case_of(tid)
        if objective is not None:
            progress.state = progress.state.model_copy(
                update={"objectives": agenda.activate(progress.state.objectives, objective)}
            )

    def _accept_language(self, action: LanguageChange, progress: TurnProgress) -> str:
        """Keep the language asked for with the conversation (it holds until the
        customer asks for another one) and return the line that says so. An unsupported one
        changes nothing."""
        language = action.language
        if language is None:
            return self._replies.text.language_unsupported
        progress.state = progress.state.model_copy(update={"reply_language": language})
        return self._replies.text.language_changed.format(language=LANGUAGE_LABELS[language])

    def _say_language(self, action: LanguageChange, progress: TurnProgress) -> None:
        line = self._accept_language(action, progress)
        progress.messages.append(OutboundMessage(text=line, reply_language=action.language))

    def _change_language(self, action: LanguageChange, progress: TurnProgress) -> None:
        language = action.language
        line = self._accept_language(action, progress)
        pending = self._pending_message(progress)
        if pending is not None:
            progress.messages.append(
                pending.model_copy(
                    update={"text": f"{line}\n\n{pending.text}", "reply_language": language}
                )
            )
        else:
            progress.messages.append(OutboundMessage(text=line, reply_language=language))

    def _reask(
        self,
        progress: TurnProgress,
        *,
        emergency: bool = False,
        menu: bool = True,
        menu_text: str | None = None,
    ) -> None:
        """Show the pending question again: the conversation's own, else the active run's;
        with nothing pending, the menu (unless `menu` is False), led by `menu_text`."""
        message = self._pending_message(progress)
        if message is None:
            if not menu and not emergency:
                return
            message = self._menu_message(progress, text=menu_text)
        progress.messages.append(self._replies.with_emergency(message) if emergency else message)

    def _pending_message(self, progress: TurnProgress) -> OutboundMessage | None:
        asking = progress.state.asking
        if asking is not None:
            return self._replies.ask(asking)
        active = progress.state.objectives.active
        run = next(
            (t for t in progress.open.values() if active is not None and t.case_id == active),
            None,
        )
        if run is None or run.status is TraversalStatus.WAITING_HUMAN:
            # An objective waiting for a person has nothing for the bot to ask.
            return None
        return self._replies.reprompt(run, back=False)

    def _menu_message(self, progress: TurnProgress, *, text: str | None = None) -> OutboundMessage:
        channel = progress.state.contact.routing_channel()
        progress.menu_shown = True
        return self._replies.menu(
            self._router.menu(channel=channel, exclude=self._not_offered()), text=text
        )

    def _not_offered(self) -> frozenset[str]:
        """Keep pinned handoff graphs out of the menu, even if they are active."""
        handoff_graph_ids = {
            ref.split("@", 1)[0]
            for ref in (self._special.handoff, self._special.voice_handoff)
            if ref is not None
        }
        return frozenset(
            entry.intent
            for graph_id in handoff_graph_ids
            for entry in self._router.catalog.for_graph(graph_id)
        )

    def _menu_lead(self, lead: MenuLead, *, person: bool) -> str | None:
        text = self._replies.text
        match lead:
            case MenuLead.PLAIN:
                line = None
            case MenuLead.UNCLEAR:
                line = text.menu_unclear
            case MenuLead.UNCLEAR_AGAIN:
                line = text.menu_unclear_again
            case MenuLead.ANYTHING_ELSE:
                line = text.menu_more
            case MenuLead.GREETING:
                line = text.menu_greeting
            case MenuLead.AGAIN:
                line = text.menu_again
        if person:
            return f"{line or text.menu}\n{text.menu_person}"
        return line


_TEXTS = {
    LineKind.NOTED: "noted",
    LineKind.ALREADY_NOTED: "already_noted",
    LineKind.STILL_NEEDED: "still_needed",
    LineKind.STOPPED: "cancelled",
    LineKind.CANNOT_STOP: "cannot_cancel",
    LineKind.WITH_TEAM: "with_team",
    LineKind.WITH_TEAM_PERSON: "with_team_person",
    LineKind.WITH_TEAM_STOP: "with_team_stop",
    LineKind.HAND_OVER: "hand_over",
}
"""The configured text (`ConversationMessages` field) of each line `Dispatcher._line` says."""


async def _configured_fill(fill: StartFill) -> StartFill:
    return fill


def _failed(progress: TurnProgress, outcome: str, error: Exception | None = None) -> None:
    """Note that dispatch could not do what the plan asked (the customer got a re-ask)."""
    progress.route["outcome"] = outcome
    progress.route["failure"] = outcome
    if error is not None:
        progress.route["error_type"] = type(error).__name__


def _close_route(span: SpanHandle, progress: TurnProgress) -> None:
    """Write the route span's closing facts. It runs in a `finally`: a failure here is
    logged, so it can never replace the turn's own exception or fail a turn that worked."""
    try:
        failure = progress.route.get("failure")
        span.update(
            metadata=_route_metadata(progress),
            error=failure if isinstance(failure, str) else None,
        )
    except Exception:
        log.warning("tracing.route_span_failed", exc_info=True)


def _route_metadata(progress: TurnProgress) -> dict[str, Attribute]:
    """The route span's closing facts. A plan with no noted outcome was a reply the
    conversation gave itself (a re-ask, the menu, a clarification, a closing line)."""
    touched = progress.touched
    run = progress.open.get(touched) if touched is not None else None
    facts: dict[str, Attribute] = {
        "outcome": "replied",
        "traversal_id": str(touched) if touched is not None else None,
        "graph": run.graph if run is not None else None,
        "messages": len(progress.messages),
        "menu_shown": progress.menu_shown,
    }
    return facts | progress.route


def _dropped(audit: Mapping[str, JsonValue], slots: set[str] | None) -> dict[str, JsonValue]:
    """The audit with the filled names at `slots` (all when None) moved to `dropped`: the
    run did not start with them."""
    filled = audit.get("filled")
    if not isinstance(filled, dict):
        return dict(audit)
    kept: dict[str, JsonValue] = {}
    earlier = audit.get("dropped")
    dropped: dict[str, JsonValue] = dict(earlier) if isinstance(earlier, dict) else {}
    for name, record in filled.items():
        slot = record.get("slot") if isinstance(record, dict) else None
        if slots is None or slot in slots:
            dropped[name] = record
        else:
            kept[name] = record
    updated: dict[str, JsonValue] = {**audit, "filled": kept}
    if dropped:
        updated["dropped"] = dropped
    return updated


def _log_filled(graph: str, audit: Mapping[str, JsonValue]) -> None:
    """Logged once the run started with them, never values."""
    filled = audit.get("filled")
    if isinstance(filled, dict) and filled:
        names = {n: r.get("origin") for n, r in filled.items() if isinstance(r, dict)}
        log.info("start_inputs.filled", graph=graph, names=names)


def _placed_confirm(text: ConversationMessages, answer: KeptAnswer) -> str | None:
    """The keep-or-change question of a placed answer, or None to skip with it: a value given
    earlier in the conversation is always asked (its label is
    masked when personal), a free-text value from the message too."""
    if answer.origin == "given":
        return text.given_confirm.format(label=answer.shown or answer.label)
    return text.placed_confirm.format(value=answer.value) if answer.free_text else None
