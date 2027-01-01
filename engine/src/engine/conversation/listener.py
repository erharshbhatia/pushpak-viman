"""What the runtime hands the conversation layer while it walks: messages and outcomes.

`on_messages` is called inside each checkpoint's unit of work with the messages that visit
produced (any wake: turn, start, signal, timer, recovery); they are written as outbound turns
+ outbox rows keyed by their `delivery_key`, so a message is sent iff its visit committed.
`on_outcome` is called inside the final checkpoint's unit of work of a wake without a waiting
caller (a callback, a timer, a human release, crash recovery); it adds what the outcome itself
asks for (the pending question; when the active objective ended, a question about the next
one up). Turn and start wakes are answered by `HandleTurn`, and cancels by the dispatcher, so
`on_outcome` skips them. No conversation state is written here (that needs the conversation
lease); the next turn prunes the ended objective from the agenda and keeps the question about
the next one pending.
Model phrasing is not run here (it would hold the checkpoint transaction open for a model
call): `LLM_PHRASED` messages go out as their validated-by-construction fallback.
One exception: the line about the next request up is worded
by the line phraser, as on a turn, within the same short limit (`conversation.lines.timeout_s`)
and checked by the same code; a failed or late call sends the configured line. Only a wake that
ends the conversation's active request makes that call.

A timer wakes a run while the customer is away (one gentle
line"): a run whose objective the customer put aside (paused or queued on the agenda) says
nothing, so a paused request's own expiry line never reaches the chat;
when the active objective ends on a timer, at most one line goes out: the run's own, else the
question about the next one up, else one plain line that the customer can come back any time.
Nothing that just ended (a paused objective whose run is gone) is ever offered.

Two lanes: a wake of the background objective's run never sends its
question (held until the run comes to the front); its messages are sent, except on a timer
wake while the front objective's run is live: a timeout or expiry line of the other request
never appears mid front flow. Those messages stay in the visit log, unsent, and are said when
the front request ends (`lane_end`: kept as held lines by the next turn, or sent here). When a
wake ends the active objective while one runs in the background, the background one comes
forward with no "shall we?": the lines held about a background request and what its run said
out of sight, the model-worded hand-over line, then its held question (the next turn keeps it
active). Values given earlier are placed for its workflow then, within the line limit (one
more call under the same exception), and kept on its objective in this checkpoint's unit
of work, so its later questions offer them keep-or-change. The held question itself is
asked as it was held: offering a value at it needs the run moved back to it, a runtime call
no checkpoint may make; on the turn, a reply that points to the
value is offered it. With no background run live, the held lines and what its run said are
said before the question about the next one up; a background request whose question expired
unseen, having done nothing else, is asked about first (it is started again on a yes: no run
can start here).
"""

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from engine.conversation import agenda
from engine.conversation.given_offer import GivenOffer, OfferScope
from engine.conversation.greeting import allows_welcome
from engine.conversation.lane_end import LaneEnd, lane_end, to_queue_front
from engine.conversation.lines import (
    ConfiguredLines,
    LineAsk,
    LineKind,
    LinePhraser,
    LineRequest,
    goal_of,
)
from engine.conversation.placed_keep import placed_answers
from engine.conversation.replies import Replies
from engine.conversation.snapshot import load_runs
from engine.conversation.understanding import parse_understanding
from engine.conversation.views import OpenTraversal
from engine.conversation.wake_context import conversation_for
from engine.domain.case import CaseId
from engine.domain.clock import Clock
from engine.domain.conversation import (
    AskingKind,
    ConversationId,
    ConversationQuestion,
    ConversationState,
    HeldLine,
    ObjectiveAgenda,
)
from engine.domain.outcome import Completed, NeedInput
from engine.domain.placement import PLACED_KEY
from engine.domain.timer import TimerPurpose
from engine.domain.traversal import Traversal, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.graph.registry import GraphRegistry
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.uow import UnitOfWork
from engine.response.composer import Composer, PhrasingScope, outbound_message
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import ReplyWriter
from engine.routing.router import Router
from engine.runtime.port import MessagesEvent, OutcomeEvent, WakeTrigger
from engine.settings import LINES_TIMEOUT_S

log = get_logger(__name__)

SHOWN_ONLY = datetime.min.replace(tzinfo=UTC)
MAX_PAUSED_RUNS = 50
MAX_RUN_TIMERS = 20
ANSWERED_BY_CALLER = frozenset({WakeTrigger.TURN, WakeTrigger.START, WakeTrigger.CANCEL})


class ConversationOutcomeListener:
    """Implements `engine.runtime.port.OutcomeListener`."""

    def __init__(
        self,
        *,
        composer: Composer,
        replies: Replies,
        writer: ReplyWriter,
        graphs: GraphRegistry,
        router: Router,
        tenant_id: str,
        clock: Clock,
        lines: LinePhraser | None = None,
        internal: Callable[[], frozenset[str]] = frozenset,
        lines_timeout_s: float = LINES_TIMEOUT_S,
    ) -> None:
        self._offer: GivenOffer | None = None
        self._placed_max_age = timedelta(hours=1)
        self._clock = clock
        self._router = router
        self._composer = composer
        self._replies = replies
        self._writer = writer
        self._graphs = graphs
        self._tenant_id = tenant_id
        self._lines = lines if lines is not None else ConfiguredLines()
        self._internal = internal
        self._lines_timeout_s = lines_timeout_s

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        traversal = await uow.traversals.get(event.traversal_id)
        if traversal is None:
            return
        if await self._away(uow, event.trigger, traversal.case_id, event.turn_id, traversal):
            log.info("messages.held_quiet", traversal_id=str(event.traversal_id))
            return
        turn = Turn(id=event.turn_id) if event.turn_id is not None else None
        conversation_id = await conversation_for(uow, traversal, turn)
        conversation = (
            await uow.conversations.get(conversation_id) if conversation_id is not None else None
        )
        if conversation is None:
            # Nothing to send to yet: the messages stay in the visit log, and the wake's
            # outcome carries them (keyed) to whoever answers the caller.
            log.info("messages.no_conversation", traversal_id=str(event.traversal_id))
            return
        await self._writer.write(
            uow,
            conversation_id=conversation.conversation_id,
            channel=conversation.channel,
            messages=[outbound_message(m) for m in event.messages],
            recovery_welcome=await self._recovery_welcome(uow, event, conversation.conversation_id),
            originating_turn_id=event.turn_id or traversal.last_input_turn_id,
            asynchronous=event.trigger not in ANSWERED_BY_CALLER,
        )

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        if event.trigger in ANSWERED_BY_CALLER:
            return
        traversal = await uow.traversals.get(event.traversal_id)
        if traversal is None:
            return
        conversation_id = await conversation_for(uow, traversal, None)
        conversation = (
            await uow.conversations.get(conversation_id) if conversation_id is not None else None
        )
        if conversation is None:
            log.info("outcome.no_conversation", traversal_id=str(event.traversal_id))
            return
        if await self._away(uow, event.trigger, traversal.case_id, None, traversal):
            log.info("outcome.held_quiet", traversal_id=str(event.traversal_id))
            return
        scope = PhrasingScope(tenant_id=self._tenant_id, traversal_id=event.traversal_id)
        messages = await self._composer.compose(event.traversal_id, event.outcome, scope)
        record = await uow.conversation_states.load(conversation.conversation_id)
        lane = record.state.objectives.background if record is not None else None
        in_lane = lane is not None and traversal.case_id == lane
        if in_lane and isinstance(event.outcome, NeedInput) and messages:
            # The background run's question is held, never sent.
            messages = messages[:-1]
        if isinstance(event.outcome, Completed) and not in_lane:
            timed_out = event.trigger is WakeTrigger.TIMER
            said = bool(messages) or bool(event.outcome.messages)
            if not (timed_out and said):
                messages.extend(
                    await self._next_up(
                        uow, conversation.conversation_id, traversal.case_id, event.turn_id
                    )
                )
            if timed_out and not messages and not said:
                messages.append(self._replies.plain(self._replies.text.idle_ended))
        if not messages:
            return
        await self._writer.write(
            uow,
            conversation_id=conversation.conversation_id,
            channel=conversation.channel,
            messages=messages,
            recovery_welcome=await self._recovery_welcome(uow, event, conversation.conversation_id),
            originating_turn_id=event.turn_id or traversal.last_input_turn_id,
            asynchronous=True,
        )
        log.info("outcome.replied", traversal_id=str(event.traversal_id), messages=len(messages))

    async def _away(
        self,
        uow: UnitOfWork,
        trigger: WakeTrigger,
        case_id: CaseId | None,
        turn_id: TurnId | None,
        traversal: Traversal,
    ) -> bool:
        """A timer woke a run the customer put aside: an objective of their conversation's
        agenda that is paused or queued, not the active one; or the background one
        while the front one's run is live (a timeout or expiry line of the
        other request never appears mid front flow; the next turn, or this listener when the
        front request ends, finds what it said in the visit log, `lane_end`). Its messages
        stay in the record only. Runs off the agenda (a request with the team, another
        conversation's) speak as before."""
        if trigger is not WakeTrigger.TIMER or case_id is None:
            return False
        turn = Turn(id=turn_id) if turn_id is not None else None
        conversation_id = await conversation_for(uow, traversal, turn)
        if conversation_id is None:
            return False
        record = await uow.conversation_states.load(conversation_id)
        if record is None:
            return False
        objectives = record.state.objectives
        if case_id in (*objectives.paused, *objectives.queued):
            return True
        front = objectives.active
        if case_id != objectives.background or front is None or front == case_id:
            return False
        return bool(await uow.traversals.list_open_for_cases([CaseId(front)], limit=1))

    async def _expiring(self, uow: UnitOfWork, run: Traversal) -> bool:
        """A run whose question is expiring: its expiry timer has fired (the run may be
        walking to its close right now, in this same sweep) or is due now."""
        if run.status not in (TraversalStatus.AWAITING_INPUT, TraversalStatus.RUNNING):
            return False
        now = self._clock.now()
        timers = await uow.timers.list_live(run.id, limit=MAX_RUN_TIMERS)
        return not any(t.purpose is TimerPurpose.PROMPT_EXPIRY and t.due_at > now for t in timers)

    async def _recovery_welcome(
        self, uow: UnitOfWork, event: MessagesEvent | OutcomeEvent, conversation_id: ConversationId
    ) -> str | None:
        if event.trigger is not WakeTrigger.RECOVERY or event.turn_id is None:
            return None
        turn = await uow.turns.get(event.turn_id)
        if turn is None or turn.conversation_id != conversation_id:
            return None
        understanding = parse_understanding(turn.understanding)
        if (
            understanding is None
            or understanding.plan is None
            or not allows_welcome(understanding.plan)
        ):
            return None
        # Recovery can run in a different worker. The plan is durable and the name stays local.
        return self._replies.text.greeting

    async def _next_up(
        self,
        uow: UnitOfWork,
        conversation_id: ConversationId,
        ended: CaseId | None,
        turn_id: TurnId | None,
    ) -> list[OutboundMessage]:
        """When the conversation's active objective ended, ask about the next one up (the
        newest paused, else the first queued) in words; nothing is resumed on its own."""
        record = await uow.conversation_states.load(conversation_id)
        if record is None or ended is None or record.state.objectives.active != ended:
            return []
        paused = [CaseId(o) for o in record.state.objectives.paused]
        runs = (
            await uow.traversals.list_open_for_cases(paused, limit=MAX_PAUSED_RUNS)
            if paused
            else []
        )
        # An objective whose run waits for a person is never asked about.
        with_team = {r.case_id for r in runs if r.status is TraversalStatus.WAITING_HUMAN}
        # A paused objective whose run has ended, or whose question has expired and is being
        # closed in this same tick (no live expiry timer left), is never offered.
        live = {r.case_id for r in runs if not await self._expiring(uow, r)}
        objectives = record.state.objectives
        objectives = objectives.model_copy(
            update={"paused": tuple(o for o in objectives.paused if o in live)}
        )
        handed = await self._hand_over(uow, record.state, objectives, conversation_id, turn_id)
        if handed is not None:
            return handed
        # No background run is live. The lines held about a background request
        # and what its run said out of sight are said now (the next turn's prune drops them);
        # one whose unseen question expired is asked about first, as no run starts here.
        lane = objectives.background
        ended_lane = await self._lane_end(uow, record.state, lane)
        said = self._held_messages((*record.state.held, *ended_lane.lines))
        if lane is not None and ended_lane.restart:
            objectives = to_queue_front(objectives, lane)
        objectives = objectives.model_copy(update={"background": None})
        remaining, up = agenda.finish(objectives, ended, with_team=with_team)
        if up is None or remaining.active is not None:
            return said
        case = await uow.cases.get(CaseId(up.objective))
        intent = case.intent if case is not None else None
        run = None
        if up.kind == "PAUSED":
            run = next((r.id for r in runs if r.case_id == up.objective), None)
        entry = self._router.catalog.get(intent) if intent is not None else None
        goal = goal_of(entry)
        kind = LineKind.NEXT_PAUSED if run is not None else LineKind.NEXT_QUEUED
        asking = ConversationQuestion(
            kind=AskingKind.NEXT_UP,
            objective=up.objective,
            intent=intent,
            title=entry.title if entry is not None else (intent or ""),
            run=run,
            asked_at=SHOWN_ONLY,  # not stored: the next turn keeps it pending
            text=self._replies.named_question(kind, goal),
        )
        message = self._replies.ask(asking)
        ask = LineAsk(kind=kind, fallback=message.text, goal=goal)
        worded = await self.worded(ask, message, conversation_id=conversation_id, turn_id=turn_id)
        return [*said, worded]

    async def _lane_end(
        self, uow: UnitOfWork, state: ConversationState, lane: UUID | None
    ) -> LaneEnd:
        if lane is None:
            return LaneEnd()
        case = await uow.cases.get(CaseId(lane))
        return await lane_end(
            uow,
            CaseId(lane),
            intent=case.intent if case is not None else None,
            tenant_id=self._tenant_id,
            failed=self._replies.text.failed,
            held=state.held,
        )

    def _held_messages(self, held: Sequence[HeldLine]) -> list[OutboundMessage]:
        """Held lines as sent: their configured text or the run's own message, each keyed so
        it goes out once (a model words held conversation lines on a turn only)."""
        return [
            self._replies.plain(line.text).model_copy(
                update={"delivery_key": line.delivery_key, "response_id": line.response_id}
            )
            for line in held
        ]

    async def _hand_over(
        self,
        uow: UnitOfWork,
        state: ConversationState,
        objectives: ObjectiveAgenda,
        conversation_id: ConversationId,
        turn_id: TurnId | None,
    ) -> list[OutboundMessage] | None:
        """The background objective takes the front seat (the next turn's
        prune makes it active): held lines, the hand-over line, then its held question (or
        its wait status). None: no background run is live, so next up is asked as before."""
        lane = objectives.background
        if lane is None:
            return None
        live = await uow.traversals.list_open_for_cases([CaseId(lane)], limit=1)
        views = await load_runs(uow, [r.id for r in live], graphs=self._graphs)
        view = next(iter(views.values()), None)
        if view is None:
            return None
        ended = await self._lane_end(uow, state, lane)
        messages = self._held_messages((*state.held, *ended.lines))
        case = await uow.cases.get(CaseId(lane))
        intent = case.intent if case is not None else None
        goal = goal_of(self._router.catalog.get(intent) if intent is not None else None)
        text = self._replies.about_fallback(LineKind.HAND_OVER, goal) or (
            self._replies.text.hand_over
        )
        ask = LineAsk(kind=LineKind.HAND_OVER, fallback=text, goal=goal)
        messages.append(
            await self.worded(
                ask, self._replies.plain(text), conversation_id=conversation_id, turn_id=turn_id
            )
        )
        await self._keep_given(uow, state, view, intent, conversation_id, turn_id)
        messages.append(self._replies.reprompt(view, back=False))
        return messages

    def connect_offer(self, offer: GivenOffer, *, max_age: timedelta) -> None:
        """Values given earlier, offered at the hand-over (the
        placement step exists only once the runtime does, so it is connected after)."""
        self._offer = offer
        self._placed_max_age = max_age

    async def _keep_given(
        self,
        uow: UnitOfWork,
        state: ConversationState,
        run: OpenTraversal,
        intent: str | None,
        conversation_id: ConversationId,
        turn_id: TurnId | None,
    ) -> None:
        """The request brought forward started before the customer
        gave the values it needs. One placement over every question of its workflow a given
        value fits, within the line limit (`lines.timeout_s`, the exception for model
        calls here); its answers are kept on the objective in this checkpoint's unit of work,
        so every later question offers its value keep-or-change (`placed_prefill`). The held
        question is asked as it was held: offering a value at it needs the run moved back to
        it (`PENDING_QUESTION`), a runtime call no checkpoint may make; a reply
        that points to the value is offered it on the turn (`GivenOffer.at_question`)."""
        offer = self._offer
        if offer is None or run.pending is None or run.case_id is None:
            return
        objective = run.case_id
        try:
            async with asyncio.timeout(self._lines_timeout_s):
                record = await offer.at_hand_over(
                    OfferScope(
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                        confirmed=state.confirmed_customer,
                    ),
                    graph=run.graph,
                    intent=intent,
                    node_id=run.pending.node_id,
                    run=run.traversal_id,
                    objective=objective,
                    offer_pending=not run.pending.options,
                )
        except TimeoutError:
            log.info("outcome.given_late", traversal_id=str(run.traversal_id))
            return
        if record is None or not record.answers:
            return
        case = await uow.cases.get(objective)
        if case is None:
            return
        answers = placed_answers(
            record,
            self._replies.text,
            now=self._clock.now(),
            max_age=self._placed_max_age,
            turn=None,
        )
        stored = case.details.get(PLACED_KEY)
        placed: dict[str, JsonValue] = dict(stored) if isinstance(stored, dict) else {}
        placed.update({a.key: a.as_json() for a in answers})
        try:
            await uow.cases.set_details(
                objective,
                details={**case.details, PLACED_KEY: placed},
                expected_version=case.version,
            )
        except ConcurrencyConflict:
            # A turn placed answers on it meanwhile: theirs are newer; nothing is kept here.
            log.info("outcome.given_conflict", traversal_id=str(run.traversal_id))
            return
        log.info(
            "outcome.given_kept",
            traversal_id=str(run.traversal_id),
            kept=[a.key for a in answers],
            offered_at=record.offered_at,
        )

    async def worded(
        self,
        ask: LineAsk,
        message: OutboundMessage,
        *,
        conversation_id: ConversationId,
        turn_id: UUID | None,
    ) -> OutboundMessage:
        """`message` (whose text is `ask.fallback`) with the line worded by the line phraser
        about the customer's goal, checked by code as on a turn: the next-up
        question here, and the hand-over line of the background request. A failed, late or
        refused line keeps the configured text; the choices stay as they are."""
        worded = await self._lines.word(
            LineRequest(
                tenant_id=self._tenant_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                message="",
                lines=(ask,),
                internal=self._internal(),
                timeout_s=self._lines_timeout_s,
            )
        )
        (text,) = worded.texts
        (record,) = worded.records
        log.info(
            "outcome.line_worded",
            kind=record.kind,
            source=record.source,
            ms=record.ms,
            failure=record.failure,
            problems=record.problems,
        )
        if text == ask.fallback or not message.text.startswith(ask.fallback):
            return message
        return message.model_copy(update={"text": text + message.text[len(ask.fallback) :]})
