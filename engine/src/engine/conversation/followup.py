"""What happens after a traversal outcome: compose it, keep the agenda in step.

- `NeedInput` / `Waiting`: the run's objective stays active; a wait without a `turn` edge gets
  the generic truthful status.
- `Handoff`: the objective is with the team until the run is released; once a team member
  picks the task up (or when the customer asked for a person) the person owns the whole chat
  (the manager derives this from the open runs and their tasks each turn).
- `Completed`: its objective leaves the agenda; the next one up (the newest paused, else the
  first queued) is asked about in words, never resumed on its own. An objective
  with the team is never next up; with nothing else to do it takes the active seat back.
- A background run's outcome (`aside`) shows only what it said before its first
  question; the question is held. When the front objective ends, the background one takes
  its seat with no "shall we?" and the dispatcher hands it over.
"""

from typing import TYPE_CHECKING

from engine.conversation import agenda
from engine.conversation.lines import Goal, LineAsk, LineKind, goal_of
from engine.conversation.quiet_run import is_quiet, stored_confirmation
from engine.conversation.replies import Replies
from engine.conversation.snapshot import graph_title, load_one
from engine.conversation.views import OpenTraversal
from engine.domain.case import CaseId
from engine.domain.clock import Clock
from engine.domain.conversation import (
    MAX_HELD_LINES,
    AskingKind,
    ConfirmedCustomer,
    ConversationId,
    ConversationQuestion,
    HeldLine,
)
from engine.domain.outcome import Completed, Handoff, NeedInput, TraversalOutcome, Waiting
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import TurnId
from engine.graph.registry import GraphRegistry
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer import Composer, PhrasingScope
from engine.response.composer_types import OutboundMessage
from engine.response.tool_evidence import tool_outcomes
from engine.routing.router import Router

if TYPE_CHECKING:
    from engine.conversation.dispatch import TurnProgress

MAX_EVIDENCE_CALLS = 200


class FollowUp:
    def __init__(
        self,
        *,
        composer: Composer,
        replies: Replies,
        router: Router,
        graphs: GraphRegistry,
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        clock: Clock,
    ) -> None:
        self._clock = clock
        self._composer = composer
        self._replies = replies
        self._router = router
        self._graphs = graphs
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id

    async def after(
        self, tid: TraversalId, outcome: TraversalOutcome, progress: "TurnProgress"
    ) -> None:
        scope = await self.phrasing_scope(tid, outcome)
        progress.messages.extend(await self._composer.compose(tid, outcome, scope))
        if isinstance(outcome, Waiting) and not outcome.messages:
            message = self._replies.waiting_outcome(outcome)
            ask = LineAsk(
                kind=LineKind.WAITING,
                fallback=message.text,
                goal=self.goal_of_run(tid, progress),
                reason=outcome.reason,
            )
            progress.say(ask, message)
        if isinstance(outcome, Completed):
            if outcome.status == "FAILED" and not outcome.messages:
                text = self._replies.text.failed
                ask = LineAsk(
                    kind=LineKind.FAILED, fallback=text, goal=self.goal_of_run(tid, progress)
                )
                progress.say(ask, self._replies.plain(text))
            objective = progress.case_of(tid)
            progress.open.pop(tid, None)
            self.finish(objective, progress)
            return
        refreshed = await self.load(tid)
        if refreshed is not None:
            progress.open[tid] = refreshed

    async def aside(
        self,
        tid: TraversalId,
        outcome: TraversalOutcome,
        progress: "TurnProgress",
        *,
        held_key: str,
    ) -> list[OutboundMessage]:
        """The outcome of the background run, and what of it the customer sees
        now. Its messages (an answer, a status) are shown; its question is held (the run waits
        at it); nothing else is added mid front flow. Completed: its objective leaves the lane,
        and a failure with nothing said is held as a line for when the front one ends. Handed
        to the team: it leaves the lane and is paused."""
        scope = await self.phrasing_scope(tid, outcome)
        shown = await self._composer.compose(tid, outcome, scope)
        if isinstance(outcome, NeedInput) and shown:
            shown = shown[:-1]  # the question, held
        objective = progress.case_of(tid)
        if isinstance(outcome, Completed):
            progress.open.pop(tid, None)
            if objective is not None:
                if outcome.status == "FAILED" and not outcome.messages:
                    self._hold(progress, objective, held_key)
                remaining, _ = agenda.finish(
                    progress.state.objectives, objective, with_team=self.with_team(progress)
                )
                progress.state = progress.state.model_copy(update={"objectives": remaining})
            return shown
        refreshed = await self.load(tid)
        if refreshed is not None:
            progress.open[tid] = refreshed
        if isinstance(outcome, Handoff) and objective is not None:
            stepped = agenda.step_aside(progress.state.objectives, objective)
            progress.state = progress.state.model_copy(update={"objectives": stepped})
        return shown

    def _hold(self, progress: "TurnProgress", objective: CaseId, key: str) -> None:
        found = progress.objective(objective)
        line = HeldLine(
            objective=objective,
            intent=found.intent if found is not None else None,
            kind=LineKind.FAILED.value,
            text=self._replies.text.failed,
            delivery_key=f"{key}:{objective.hex}",
        )
        held = (*progress.state.held, line)[-MAX_HELD_LINES:]
        progress.state = progress.state.model_copy(update={"held": held})

    def finish(
        self, objective: CaseId | None, progress: "TurnProgress", *, ask_next: bool = True
    ) -> None:
        """Take an ended objective off the agenda; ask about the next one up,
        unless `ask_next` is False (something else starts at once).
        when the front objective ended and one runs in the background, that one takes the
        front seat instead (handed over by the dispatcher once the action is done); lines held
        about a background request are said first."""
        if objective is None:
            return
        state = progress.state
        ended_front = state.objectives.active == objective
        remaining, up = agenda.finish(
            state.objectives,
            objective,
            with_team=self.with_team(progress),
            promote=ask_next,
        )
        progress.state = state.model_copy(update={"objectives": remaining})
        if not ended_front or not ask_next:
            return
        self._say_held(progress)
        background = state.objectives.background
        if background is not None and remaining.active == background:
            progress.handed_over = CaseId(background)
            return
        if up is None or remaining.active is not None:
            return
        waiting = progress.objective(up.objective)
        intent = waiting.intent if waiting is not None else None
        run = waiting.live_run if waiting is not None and up.kind == "PAUSED" else None
        kind = LineKind.NEXT_PAUSED if run is not None else LineKind.NEXT_QUEUED
        goal = self.goal(intent)
        asking = ConversationQuestion(
            kind=AskingKind.NEXT_UP,
            objective=up.objective,
            intent=intent,
            title=self.intent_title(intent),
            run=run,
            asked_at=self._clock.now(),
            text=self._replies.named_question(kind, goal),
        )
        progress.state = progress.state.model_copy(update={"asking": asking})
        message = self._replies.ask(asking)
        ask = LineAsk(kind=kind, fallback=message.text, goal=goal)
        progress.say(ask, message, asking)

    def _say_held(self, progress: "TurnProgress") -> None:
        """Lines held about a background request, each sent once (its delivery key); they
        leave the state with this turn's save. The conversation's own (its failure) are worded
        about it; what its run said on a timer wake (`lane_end`) goes out word for word."""
        held, state = progress.state.held, progress.state
        if not held:
            return
        progress.state = state.model_copy(update={"held": ()})
        for line in held:
            message = self._replies.plain(line.text).model_copy(
                update={"delivery_key": line.delivery_key, "response_id": line.response_id}
            )
            if line.kind is None:
                progress.messages.append(message)
                continue
            ask = LineAsk(kind=LineKind(line.kind), fallback=line.text, goal=self.goal(line.intent))
            progress.say(ask, message)

    def hand_over(self, intent: str | None, progress: "TurnProgress") -> None:
        """The line that brings the background request to the front, before
        its held messages and question; worded by the model on every turn (taps included),
        naming the request by its `about` phrase when the model does not word it."""
        goal = self.goal(intent)
        text = self._replies.about_fallback(LineKind.HAND_OVER, goal) or (
            self._replies.text.hand_over
        )
        progress.say(
            LineAsk(kind=LineKind.HAND_OVER, fallback=text, goal=goal), self._replies.plain(text)
        )

    @staticmethod
    def with_team(progress: "TurnProgress") -> frozenset[CaseId]:
        """Objectives whose run waits for a person: never asked about as next up.
        Either phase: a picked-up task is not the bot's to continue either."""
        return frozenset(
            view.case_id
            for view in progress.open.values()
            if view.status is TraversalStatus.WAITING_HUMAN and view.case_id is not None
        )

    def intent_title(self, intent: str | None) -> str:
        """The request's name for the models that read replies: the intent's menu label, else
        its workflow's title; never said in a line, never a choice."""
        entry = self._router.catalog.get(intent) if intent is not None else None
        if entry is None:
            return intent or ""
        return entry.menu_label or entry.title

    def choice_label(self, intent: str | None) -> str | None:
        """What a choice about this request shows; None: it is not offered as one."""
        entry = self._router.catalog.get(intent) if intent is not None else None
        return entry.label if entry is not None else None

    def goal(self, intent: str | None) -> Goal | None:
        """What the customer wants, for wording a line about it."""
        return goal_of(self._router.catalog.get(intent) if intent is not None else None)

    def goal_of_run(self, tid: TraversalId, progress: "TurnProgress") -> Goal | None:
        objective = progress.objective(progress.case_of(tid))
        if objective is not None and objective.intent:
            return self.goal(objective.intent)
        traversal = progress.open.get(tid)
        entries = self._router.catalog.for_graph(traversal.graph_id) if traversal else ()
        return goal_of(entries[0]) if entries else None

    async def load(self, tid: TraversalId) -> OpenTraversal | None:
        async with self._uow_factory() as uow:
            return await load_one(uow, tid, graphs=self._graphs)

    async def quiet(self, tid: TraversalId, turn: TurnId) -> bool:
        """The run has said, written and asked nothing yet but its pending question, and
        `turn` did not start it (`quiet_run`)."""
        return await is_quiet(self._uow_factory, tid, turn)

    async def stored_confirmation(
        self, conversation_id: ConversationId
    ) -> ConfirmedCustomer | None:
        """The account confirmation as stored now (`quiet_run.stored_confirmation`)."""
        return await stored_confirmation(self._uow_factory, conversation_id)

    async def phrasing_scope(self, tid: TraversalId, outcome: TraversalOutcome) -> PhrasingScope:
        """Tool outcomes are read only when a message will be phrased (claims need them)."""
        if not any(m.mode == "LLM_PHRASED" for m in outcome.messages):
            return PhrasingScope(tenant_id=self._tenant_id, traversal_id=tid)
        async with self._uow_factory() as uow:
            page = await uow.tool_calls.list_for_traversal(tid, limit=MAX_EVIDENCE_CALLS)
        return PhrasingScope(
            tenant_id=self._tenant_id, traversal_id=tid, tool_outcomes=tool_outcomes(page.items)
        )

    def title(self, graph: str) -> str:
        return graph_title(self._graphs, graph)
