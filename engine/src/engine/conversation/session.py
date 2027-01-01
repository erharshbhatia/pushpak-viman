"""Reads and writes of one turn's conversation state (the manager's persistence side).

`load` gathers what the reading and the rules need (state, the objective set and the live
runs of the agenda, customer references, recent turns); `record_plan` stores the turn record
before dispatch; `save` commits the turn's result in one unit of work: the
outbound turns and outbox rows, the inbound turns' record, the conversation owner, and the
state (fenced by the lease).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from engine.conversation import agenda
from engine.conversation.confirmation import confirmation_lapsed
from engine.conversation.customer_context import CustomerContextFetch, CustomerContexts
from engine.conversation.human import HumanThread
from engine.conversation.lane_end import LaneEnd, lane_end, to_queue_front, with_lines
from engine.conversation.lines import LineKind, goal_of
from engine.conversation.objectives import Objectives, ObjectiveSet
from engine.conversation.reading_input import VOICE_RECENT_LIMIT, RecentTurn
from engine.conversation.replies import Replies
from engine.conversation.snapshot import load_runs
from engine.conversation.understanding import TurnUnderstanding, parse_understanding
from engine.conversation.views import OpenTraversal
from engine.domain.case import ACTIVE_CASE_STATUSES, CaseId
from engine.domain.clock import Clock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import (
    AskingKind,
    ConversationId,
    ConversationOwner,
    ConversationQuestion,
    ConversationState,
    ConversationStateRecord,
    TurnDirection,
    TurnRecord,
)
from engine.domain.customer_context import CustomerContext
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import TurnId
from engine.graph.registry import GraphRegistry
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import ReplyWriter, payload_message
from engine.routing.router import Router

if TYPE_CHECKING:
    from engine.conversation.dispatch import TurnProgress

RECENT_TURNS = 8
LEAD_TURNS = 20
"""How far back a failed turn's own lines are looked for: more than one turn ever writes
ahead of its run."""
QUESTION_BEFORE_MESSAGE = timedelta(milliseconds=1)
MAX_CUSTOMER_CASES = 10
"""A customer's open objectives read per reference for a person-handled run."""
MAX_LIVE_RUNS = 50
"""Live runs read for the agenda's objectives (the agenda is capped; one live run each)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnContext:
    conversation_id: ConversationId
    channel: str
    state: ConversationState
    open: Mapping[TraversalId, OpenTraversal]
    """Live runs of the agenda's objectives."""
    objectives: ObjectiveSet
    refs: tuple[str, ...]
    recent: tuple[RecentTurn, ...]
    customer_fetch: CustomerContextFetch
    has_outbound: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredReplies:
    messages: list[OutboundMessage]
    understanding: TurnUnderstanding | None


class ConversationSession:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        graphs: GraphRegistry,
        router: Router,
        replies: Replies,
        writer: ReplyWriter,
        customer_contexts: CustomerContexts,
        human: HumanThread,
        objectives: Objectives,
        tenant_id: str,
        owner: str,
        confirmation_idle: timedelta,
        recent_window: timedelta,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._graphs = graphs
        self._router = router
        self.replies = replies
        self._writer = writer
        self._customer_contexts = customer_contexts
        self._human = human
        self._objectives = objectives
        self.tenant_id = tenant_id
        self._owner = owner
        self._confirmation_idle = confirmation_idle
        self._recent_window = recent_window

    async def load(
        self,
        record: ConversationStateRecord,
        *,
        opening: bool = False,
        prefetch: bool = True,
        arrived_at: datetime | None = None,
    ) -> TurnContext:
        """`arrived_at`: when the first message of the batch arrived (the account
        confirmation lapses on a long gap before it)."""
        state = record.state
        fetch = (
            self._customer_contexts.start(
                record.conversation_id, state.contact, state.customer_context
            )
            if prefetch
            else CustomerContextFetch()
        )
        # The conversation's first objective waits for the customer's references, so a
        # returning customer's open objective (or the person handling it) is found.
        first = opening or state.objectives.is_empty
        customer_context = await fetch.wait(None if first else 0)
        refs = customer_context.customer_refs if customer_context is not None else ()
        async with self._uow_factory() as uow:
            if arrived_at is not None:
                state = await self._lapse_confirmation(uow, record, state, arrived_at)
            conversation = await uow.conversations.get(record.conversation_id)
            has_outbound = await uow.turns.has_outbound(record.conversation_id)
            # The reading sees only turns inside the repeat window: what was said longer ago
            # is not carried into a request's details (the start-input rules' 24 hours).
            shown_since = (arrived_at or self._clock.now()) - self._recent_window
            recent_limit = (
                VOICE_RECENT_LIMIT
                if state.contact.routing_channel() is ContactChannel.VOICE
                else RECENT_TURNS
            )
            recent = [
                turn
                for turn in await uow.turns.recent(record.conversation_id, limit=recent_limit)
                if (turn.direction is TurnDirection.OUT or turn.processed_at is not None)
                and turn.created_at >= shown_since
            ]
            live, with_team = await _live_objectives(uow, state)
            pending = await _pending_objectives(uow, state, live)
            ended = await self._lane_end(uow, state)
            await uow.commit()
        state, up = _prune(state, live, pending, with_team, ended)
        objectives = await self._objectives.load(
            state,
            conversation_id=record.conversation_id,
            customer_ref=state.confirmed_ref,
            now=self._clock.now(),
        )
        if up is not None and state.asking is None:
            asked_at = (arrived_at or self._clock.now()) - QUESTION_BEFORE_MESSAGE
            state = state.model_copy(update={"asking": self._next_up(up, objectives, asked_at)})
        runs = [
            o.live_run
            for o in (objectives.active, objectives.background, *objectives.paused)
            if o is not None and o.live_run is not None
        ]
        async with self._uow_factory() as uow:
            open_set = await load_runs(uow, runs, graphs=self._graphs)
            open_set |= await self._customer_human_runs(uow, state, refs, record.conversation_id)
        channel = conversation.channel if conversation is not None else state.contact.channel
        return TurnContext(
            conversation_id=record.conversation_id,
            channel=channel,
            state=state,
            open=open_set,
            objectives=objectives,
            refs=refs,
            recent=recent_lines(recent),
            customer_fetch=fetch,
            has_outbound=has_outbound,
        )

    async def _customer_human_runs(
        self,
        uow: UnitOfWork,
        state: ConversationState,
        refs: tuple[str, ...],
        conversation_id: ConversationId,
    ) -> dict[TraversalId, OpenTraversal]:
        """Runs of this customer's open objectives that wait for a person: once
        the person owns the chat, a returning customer's messages go to that
        person, from any conversation. Whether the customer asked for the person is recorded
        in the conversation the task came from, so it is read from there."""
        confirmed = state.confirmed_ref
        wanted = (confirmed,) if confirmed is not None else refs
        cases: list[CaseId] = []
        for ref in wanted:
            for case in await uow.cases.find_active_for_customer(
                self.tenant_id, ref, limit=MAX_CUSTOMER_CASES
            ):
                cases.append(case.case_id)
        if not cases:
            return {}
        runs = await uow.traversals.list_open_for_cases(cases, limit=MAX_LIVE_RUNS)
        waiting = [r.id for r in runs if r.status is TraversalStatus.WAITING_HUMAN]
        views = await load_runs(uow, waiting, graphs=self._graphs)
        for tid, view in views.items():
            task = view.task
            if task is None or task.claimed or task.conversation_id in (None, conversation_id):
                continue
            origin = await uow.conversation_states.load(ConversationId(task.conversation_id))
            if origin is not None and task.task_id in origin.state.person_requested:
                views[tid] = replace(view, task=replace(task, person_requested=True))
        return views

    async def _lane_end(self, uow: UnitOfWork, state: ConversationState) -> LaneEnd:
        """What the background objective's run said on a timer wake while the
        front request ran (sent by nobody: kept as held lines here, under the lease), and
        whether it ended at the expiry of a question nobody saw (`lane_end`)."""
        lane = state.objectives.background
        if lane is None:
            return LaneEnd()
        case = await uow.cases.get(CaseId(lane))
        return await lane_end(
            uow,
            CaseId(lane),
            intent=case.intent if case is not None else None,
            tenant_id=self.tenant_id,
            failed=self.replies.text.failed,
            held=state.held,
        )

    def _next_up(
        self, up: agenda.NextUp, objectives: ObjectiveSet, asked_at: datetime
    ) -> ConversationQuestion:
        """The active objective ended in the background, and the listener asked about the
        next one up then (before this message arrived): that question is now pending."""
        waiting = next(
            (o for o in (*objectives.paused, *objectives.queued) if o.id == up.objective), None
        )
        intent = waiting.intent if waiting is not None else None
        entry = self._router.catalog.get(intent) if intent is not None else None
        run = waiting.live_run if waiting is not None and up.kind == "PAUSED" else None
        kind = LineKind.NEXT_PAUSED if run is not None else LineKind.NEXT_QUEUED
        return ConversationQuestion(
            kind=AskingKind.NEXT_UP,
            objective=up.objective,
            intent=intent,
            title=entry.title if entry is not None else (intent or ""),
            run=run,
            asked_at=asked_at,
            # A re-ask names the request as the listener's plain line did.
            text=self.replies.named_question(kind, goal_of(entry)),
        )

    async def _lapse_confirmation(
        self,
        uow: UnitOfWork,
        record: ConversationStateRecord,
        state: ConversationState,
        arrived_at: datetime,
    ) -> ConversationState:
        """Clear an account confirmation that lapsed before this message.
        The fenced clear removes it only if it is still the one judged lapsed, so a
        confirmation made meanwhile is kept; the turn then proceeds with none."""
        if state.confirmed_ref is None:
            return state
        previous_turn = (
            await uow.turns.get(TurnId(state.last_turn_id))
            if state.last_turn_id is not None
            else None
        )
        previous = previous_turn.created_at if previous_turn is not None else None
        confirmed = state.confirmed_customer
        confirmed_at = confirmed.confirmed_at if confirmed is not None else None
        if not confirmation_lapsed(
            confirmed_at, previous, arrived_at, idle=self._confirmation_idle
        ):
            return state
        await uow.conversation_states.clear_confirmation(
            record.conversation_id, confirmed_at=confirmed_at
        )
        return state.model_copy(update={"confirmed_customer": None})

    async def collect_refs(self, context: TurnContext) -> tuple[str, ...]:
        """The customer's references, waiting up to the configured time (a returning
        customer's open objective is found by its reference)."""
        if context.customer_fetch.task is None:
            return context.refs
        result = await context.customer_fetch.wait(self._customer_contexts.settings.wait_s)
        return result.customer_refs if result is not None else context.refs

    async def record_plan(
        self,
        record: ConversationStateRecord,
        batch: Sequence[TurnRecord],
        understanding: TurnUnderstanding,
        *,
        token: str,
    ) -> bool:
        """Store the turn record before dispatch, fenced by the lease as
        `abandon` is. Returns False when the lease was lost (the new holder replays)."""
        async with self._uow_factory() as uow:
            current = await uow.conversation_states.load(record.conversation_id)
            if current is None or current.lease_owner != token:
                return False
            try:
                for turn in batch:
                    await uow.turns.record_plan(turn.turn_id, understanding=understanding.stored())
            except NotFound:
                return False  # Processed meanwhile by another holder: its record is final.
            await uow.commit()
        return True

    async def write_lead(
        self, conversation_id: ConversationId, channel: str, messages: Sequence[OutboundMessage]
    ) -> None:
        """Implements `engine.conversation.dispatch.LeadWriter`: the turn's lines said before a
        run takes it, committed now so they are delivered before the run's checkpoint messages.
        `save` finds them by their keys and writes nothing twice."""
        async with self._uow_factory() as uow:
            await self._writer.write(
                uow, conversation_id=conversation_id, channel=channel, messages=messages
            )
            await uow.commit()

    async def save(
        self,
        record: ConversationStateRecord,
        context: TurnContext,
        progress: "TurnProgress",
        *,
        batch: Sequence[TurnRecord],
        understanding: TurnUnderstanding,
        owner: ConversationOwner,
        lease_owner: str,
    ) -> tuple[ConversationStateRecord, list[OutboundMessage]]:
        now = self._clock.now()
        state = progress.state.model_copy(update={"last_turn_id": batch[-1].turn_id})
        customer_context = context.customer_fetch.ready()
        if customer_context is not None:
            state = state.model_copy(update={"customer_context": customer_context})
        messages = self._writer.cleaned(progress.messages)
        async with self._uow_factory() as uow:
            state = await self._link_touched_case(uow, state, progress, record.conversation_id)
            written = await self._writer.write(
                uow,
                conversation_id=record.conversation_id,
                channel=context.channel,
                messages=messages,
                dedupe_prefix=str(batch[0].turn_id),
                originating_turn_id=batch[0].turn_id,
            )
            if written and (not context.has_outbound or batch[0].understanding is not None):
                # A graph checkpoint may already have queued the first reply with its welcome.
                first = await uow.turns.get(written[0])
                if first is not None:
                    reply = payload_message(first.content)
                    if reply.welcome_length:
                        messages[0] = reply.model_copy(
                            update={"delivery_key": messages[0].delivery_key}
                        )
            stored = understanding.model_copy(
                update={
                    "replies": [str(t) for t in written],
                    "start_inputs": progress.start_inputs,
                }
            ).stored()
            for turn in batch:
                await uow.turns.mark_processed(turn.turn_id, now=now, understanding=stored)
            conversation = await uow.conversations.get(record.conversation_id)
            if conversation is not None and conversation.owner is not owner:
                await uow.conversations.set_owner(record.conversation_id, owner=owner)
            saved = await uow.conversation_states.save(
                record.conversation_id,
                state,
                expected_version=record.version,
                owner=lease_owner,
                now=now,
            )
            await uow.commit()
        self._customer_contexts.saved(record.conversation_id, customer_context)
        return saved, messages

    async def save_opening(
        self,
        record: ConversationStateRecord,
        state: ConversationState,
        *,
        channel: str,
        messages: Sequence[OutboundMessage],
        lease_owner: str,
        customer_context: CustomerContext | None,
    ) -> list[OutboundMessage]:
        """Save the state and the opening messages of a (re)opened conversation."""
        if customer_context is not None:
            state = state.model_copy(update={"customer_context": customer_context})
        messages = self._writer.cleaned(messages)
        async with self._uow_factory() as uow:
            written = await self._writer.write(
                uow,
                conversation_id=record.conversation_id,
                channel=channel,
                messages=messages,
                welcome_only=bool(messages and messages[0].welcome_length),
            )
            await uow.conversation_states.save(
                record.conversation_id,
                state,
                expected_version=record.version,
                owner=lease_owner,
                now=self._clock.now(),
            )
            await uow.commit()
        self._customer_contexts.saved(record.conversation_id, customer_context)
        return list(messages) if written else []

    async def abandon(
        self,
        record: ConversationStateRecord,
        batch: Sequence[TurnRecord],
        *,
        reason: str,
        token: str,
    ) -> None:
        """Close turns whose handling raised: an apology reply, the turns marked processed
        with the failure recorded; fenced by the lease (only while `token` still holds it).
        A language the turn had already told the customer it would continue in is kept with
        the conversation: that line was sent, so it holds like any other accepted one."""
        async with self._uow_factory() as uow:
            current = await uow.conversation_states.load(record.conversation_id)
            if current is None or current.lease_owner != token:
                return
            said = await _language_said_since(uow, record.conversation_id, batch[0])
            if said is not None and said != current.state.reply_language:
                try:
                    await uow.conversation_states.save(
                        record.conversation_id,
                        current.state.model_copy(update={"reply_language": said}),
                        expected_version=current.version,
                        owner=token,
                        now=self._clock.now(),
                    )
                except LeaseLost:
                    return  # another worker holds the conversation now: the turns are its to close
            written = await self._writer.write(
                uow,
                conversation_id=record.conversation_id,
                channel=current.state.contact.channel,
                messages=[self.replies.plain(self.replies.text.apology)],
                dedupe_prefix=f"{batch[0].turn_id}:abandoned",
            )
            stored = TurnUnderstanding(
                source="none", act="ABANDONED", failure=reason, replies=[str(t) for t in written]
            ).stored()
            for turn in batch:
                await uow.turns.mark_processed(
                    turn.turn_id, now=self._clock.now(), understanding=stored
                )
            await uow.commit()

    async def _link_touched_case(
        self,
        uow: UnitOfWork,
        state: ConversationState,
        progress: "TurnProgress",
        conversation_id: ConversationId,
    ) -> ConversationState:
        """A turn that reached a run of another conversation's objective (a confirmed repeat)
        links this conversation to it, so background replies and the `conversation` variable
        follow the customer to where they are now."""
        if progress.touched is None:
            return state
        traversal = await uow.traversals.get(progress.touched)
        if traversal is None:
            return state
        await uow.cases.link_conversation(
            traversal.case_id, conversation_id, tenant_id=self.tenant_id, now=self._clock.now()
        )
        return state

    async def replies_of(self, turn: TurnRecord) -> StoredReplies:
        """The replies recorded for an already handled inbound turn (duplicate delivery)."""
        understanding = parse_understanding(turn.understanding)
        if understanding is None:
            return StoredReplies(messages=[], understanding=None)
        messages = []
        async with self._uow_factory() as uow:
            for raw in understanding.replies:
                stored = await uow.turns.get(TurnId(UUID(raw)))
                if stored is not None:
                    messages.append(payload_message(stored.content))
        return StoredReplies(messages=messages, understanding=understanding)

    async def post_to_agent(self, traversal_id: TraversalId, text: str) -> bool:
        async with self._uow_factory() as uow:
            note = await self._human.append_customer_turn(uow, traversal_id=traversal_id, text=text)
            await uow.commit()
        return note is not None


def _prune(
    state: ConversationState,
    live: set[CaseId],
    pending: set[CaseId],
    with_team: set[CaseId],
    ended: LaneEnd | None = None,
) -> tuple[ConversationState, agenda.NextUp | None]:
    """Drop ended objectives from the agenda; when the active one ended, say what is next (an
    objective whose run waits for a person is never next up). What
    the background run said out of sight is held (`ended.lines`); a background request whose
    unseen question expired stays to be started again (`ended.restart`): in its lane while
    the front one runs, else first in the queue, asked about as the listener did."""
    ended = ended if ended is not None else LaneEnd()
    objectives = state.objectives
    up: agenda.NextUp | None = None
    held = with_lines(state.held, ended.lines)
    lane = objectives.background
    if ended.restart and lane is not None:
        pending = pending | {CaseId(lane)}
    front = objectives.active
    if front is not None and front not in live | pending:
        # The listener already said what comes next (the next-up question, or the hand-over of
        # the background request with the lines held for it).
        if ended.restart and lane is not None:
            objectives = to_queue_front(objectives, lane)
        objectives, up = agenda.finish(objectives, front, with_team=with_team)
        held = ()
    remaining = agenda.prune(objectives, live, pending)
    if remaining.active is not None:
        up = None
    return state.model_copy(update={"objectives": remaining, "held": held}), up


async def _live_objectives(
    uow: UnitOfWork, state: ConversationState
) -> tuple[set[CaseId], set[CaseId]]:
    """Agenda objectives with a live run, so a paused objective is never pruned while its
    run lives; and those of them whose run waits for a person."""
    on_agenda = state.objectives
    ids = [
        CaseId(o)
        for o in (on_agenda.active, on_agenda.background, *on_agenda.paused, *on_agenda.queued)
        if o is not None
    ]
    live: set[CaseId] = set()
    with_team: set[CaseId] = set()
    if ids:
        runs = await uow.traversals.list_open_for_cases(ids, limit=MAX_LIVE_RUNS)
        live |= {run.case_id for run in runs}
        with_team |= {r.case_id for r in runs if r.status is TraversalStatus.WAITING_HUMAN}
    return live, with_team


async def _pending_objectives(
    uow: UnitOfWork, state: ConversationState, live: set[CaseId]
) -> set[CaseId]:
    """Agenda objectives without a live run that are still open (not started yet, or a start
    that failed): they stay on the agenda."""
    on_agenda = state.objectives
    pending: set[CaseId] = set()
    for objective in (on_agenda.active, on_agenda.background, *on_agenda.queued):
        if objective is None or objective in live:
            continue
        case = await uow.cases.get(CaseId(objective))
        if case is not None and case.status in ACTIVE_CASE_STATUSES:
            pending.add(case.case_id)
    return pending


def recent_lines(turns: Sequence[TurnRecord]) -> tuple[RecentTurn, ...]:
    """Repository order (newest first) → oldest-first speaker lines for the reading."""
    lines: list[RecentTurn] = []
    for turn in reversed(turns):
        if turn.direction is TurnDirection.IN:
            text = turn.content.get("text")
            if isinstance(text, str) and text:
                lines.append(RecentTurn(speaker="customer", text=text))
        elif "message" in turn.content:
            message = payload_message(turn.content)
            if message.context_text or not message.welcome_length:
                lines.append(RecentTurn(speaker="assistant", text=message.context_text))
    return tuple(lines)


async def _language_said_since(
    uow: UnitOfWork, conversation_id: ConversationId, first: TurnRecord
) -> str | None:
    """The language of the newest "I'll continue in …" line stored after the inbound turn
    `first`, or None."""
    for turn in await uow.turns.recent(conversation_id, limit=LEAD_TURNS):
        if turn.turn_id == first.turn_id:
            return None
        message = turn.content.get("message")
        language = message.get("reply_language") if isinstance(message, dict) else None
        if turn.direction is TurnDirection.OUT and isinstance(language, str):
            return language
    return None
