"""Values the customer gave earlier, offered on every start and every return.

A typed start places the message and the given values in one placement call
(`HandleTurn._place`, through `fitting`). Every other moment a workflow needs a value the
customer may already have given goes through `GivenOffer`, which asks the placement reading
about the given values alone:

- `at_start`: a start with no request to place: a tap, a yes to "next up", a queued objective
  started (`StartObjective`), a failed one retried (`Retry`). Only the questions a given value
  fits are sent, with the message when one was typed, so an answer in it still wins.
- `at_question`: the question a run waits at: a paused run resumed (`Resume`), a reply that
  does not fit the pending question (offered only when the reply points to the value, so
  "the earlier one" is offered it and any other unfit reply is asked again), and a held
  question brought to the front by a turn (`at_hand_over`, over the
  whole workflow, as at a start, since the request started before the values were given).
  The record names the question
  (`PlacementRecord.offered_at`); dispatch asks it afresh (`PENDING_QUESTION`), and the node
  itself asks keep-or-change (`placed_prefill`).

The keep-or-change rules hold unchanged: the recall applies the account rule and keeps short values
only; `fits` checks the structure; the model sees shapes, never the value; use is always
keep-or-change; the offer shows a personal value masked; a value in the current message wins. What a
run was told at the very question it waits at is never offered back to it.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from engine.conversation.given_values import GivenValue, GivenValues, fitting
from engine.conversation.placement import (
    KeptAnswer,
    Placed,
    PlacementRecord,
    PlacementRequest,
    Placer,
    checked,
    checked_reuse,
)
from engine.domain.conversation import ConfirmedCustomer
from engine.graph.analysis.question_map import WorkflowMap
from engine.observability.logging import get_logger

log = get_logger(__name__)

type MapSource = Callable[[str], WorkflowMap | None]
"""The workflow map of a root graph (`id@version`), or None when it is unknown."""

type Return = Literal["return", "unfit"]
"""Why a pending question is offered a value: a return to it, or a reply that did not fit."""


@dataclass(frozen=True, slots=True, kw_only=True)
class OfferScope:
    conversation_id: UUID
    turn_id: UUID | None
    """The message being handled; None at the listener's hand-over after a wake."""
    confirmed: ConfirmedCustomer | None
    """The account confirmed now: the recall's account rule."""
    text: str = ""
    """The customer's message; empty for a tap, or when no message asks (a hand-over)."""


def _none(_: GivenValue) -> bool:
    return False


class GivenOffer:
    def __init__(
        self,
        *,
        given: GivenValues,
        placer: Placer,
        maps: MapSource,
        tenant_id: str,
        timeout_s: float,
    ) -> None:
        self._given = given
        self._placer = placer
        self._maps = maps
        self._tenant_id = tenant_id
        self._timeout_s = timeout_s
        """The model's limit (the start limit, for a reply that does not fit too: the placement
        reading's own limit was too short on real Gemini; the offer runs beside it, and only when a
        value given earlier fits the pending question)."""

    async def fitting(
        self,
        scope: OfferScope,
        workflow: WorkflowMap,
        *,
        leave_out: Callable[[GivenValue], bool] = _none,
    ) -> tuple[tuple[GivenValue, ...], frozenset[str]]:
        """The conversation's given values that fit a question of `workflow` (all but those
        `leave_out` names), and the keys of the questions they fit."""
        recalled = await self._given.recall(scope.conversation_id, confirmed=scope.confirmed)
        return fitting(workflow, [g for g in recalled if not leave_out(g)])

    async def at_start(
        self, scope: OfferScope, *, graph: str, intent: str, objective: UUID | None = None
    ) -> PlacementRecord | None:
        """A start with no request to place (module docstring). One model call, only when a
        given value fits a question of the workflow; None when nothing fits."""
        full = self._maps(graph)
        if full is None:
            return None
        given, targets = await self.fitting(scope, full)
        if not given:
            return None
        workflow = replace(full, questions=tuple(q for q in full.questions if q.key in targets))
        placed = await self._place(scope, workflow, given)
        kept, dropped = _kept(workflow, scope.text, placed, given)
        record = PlacementRecord(
            trigger="start",
            graph=graph,
            intent=intent,
            objective=objective,
            answers=kept,
            proposed=_proposed(placed),
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
            given=len(given),
        )
        log.info(
            "placement.given_start",
            graph=graph,
            given=len(given),
            reused=[a.key for a in kept if a.origin == "given"],
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
        )
        return record

    async def at_question(
        self,
        scope: OfferScope,
        *,
        graph: str,
        node_id: str,
        run: UUID,
        objective: UUID,
        trigger: Return,
    ) -> PlacementRecord | None:
        """The question `run` (of root graph `graph`) waits at, `node_id` (module docstring).
        The record keeps one given value for it and names it in `offered_at`; None when
        nothing is offered (no fitting value, an answer in the message, a value meant as
        another one, an unfit reply that does not point to it, or no model in time)."""
        full = self._maps(graph)
        question = next((q for q in full.questions if q.node_id == node_id), None) if full else None
        if full is None or question is None:
            return None
        workflow = replace(full, questions=(question,))
        given, _ = await self.fitting(
            scope,
            workflow,
            leave_out=lambda g: g.traversal_id == run and g.source == question.key,
        )
        if not given:
            return None
        unfit = trigger == "unfit"
        # Sent as an ordinary question, not as the one on screen: the question on screen is
        # never placed, but here it is the one the value is offered at.
        placed = await self._place(scope, workflow, given)
        kept, dropped = _kept(workflow, scope.text, placed, given)
        # An answer in the message wins: `checked_reuse` keeps no given value beside it.
        reused = [a for a in kept if a.origin == "given"]
        offered = [a for a in reused if a.referred or not unfit]
        dropped += [f"{a.key}:given.unreferred" for a in reused if a not in offered]
        log.info(
            "placement.given_question",
            trigger=trigger,
            graph=graph,
            given=len(given),
            offered=bool(offered),
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
        )
        if not offered:
            return None
        return PlacementRecord(
            trigger=trigger,
            graph=graph,
            objective=objective,
            answers=offered[:1],
            proposed=_proposed(placed),
            dropped=dropped,
            ms=placed.ms,
            given=len(given),
            offered_at=question.key,
        )

    async def at_hand_over(
        self,
        scope: OfferScope,
        *,
        graph: str,
        intent: str | None,
        node_id: str,
        run: UUID,
        objective: UUID,
        offer_pending: bool,
    ) -> PlacementRecord | None:
        """A request started in the background before the customer
        gave the values it needs comes to the front. One placement over every question of its
        workflow a given value fits, as at a start, so a later question offers the value too;
        the question the run waits at is named in `offered_at` when it gets one (and only
        when `offer_pending`: a fixed-choice question is asked again as held). What the run
        was told at that very question is never offered back. None when nothing fits."""
        full = self._maps(graph)
        if full is None:
            return None
        pending = next((q for q in full.questions if q.node_id == node_id), None)
        given, targets = await self.fitting(
            scope,
            full,
            leave_out=lambda g: (
                pending is not None and g.traversal_id == run and g.source == pending.key
            ),
        )
        if pending is not None and not offer_pending:
            targets = targets - {pending.key}
        if not given or not targets:
            return None
        workflow = replace(full, questions=tuple(q for q in full.questions if q.key in targets))
        placed = await self._place(scope, workflow, given)
        kept, dropped = _kept(workflow, scope.text, placed, given)
        offered_at = (
            pending.key if pending is not None and any(a.key == pending.key for a in kept) else None
        )
        log.info(
            "placement.given_hand_over",
            graph=graph,
            given=len(given),
            reused=[a.key for a in kept if a.origin == "given"],
            offered_at=offered_at,
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
        )
        if not kept:
            return None
        return PlacementRecord(
            trigger="return",
            graph=graph,
            intent=intent,
            objective=objective,
            answers=kept,
            proposed=_proposed(placed),
            dropped=dropped,
            ms=placed.ms,
            failure=placed.failure,
            given=len(given),
            offered_at=offered_at,
        )

    async def _place(
        self,
        scope: OfferScope,
        workflow: WorkflowMap,
        given: tuple[GivenValue, ...],
    ) -> Placed:
        return await self._placer.place(
            PlacementRequest(
                tenant_id=self._tenant_id,
                conversation_id=scope.conversation_id,
                turn_id=scope.turn_id,
                text=scope.text,
                map=workflow,
                timeout_s=self._timeout_s,
                given=given,
            )
        )


def _kept(
    workflow: WorkflowMap, text: str, placed: Placed, given: tuple[GivenValue, ...]
) -> tuple[list[KeptAnswer], list[str]]:
    """Answers in the message (a typed one only; they win), then the given values kept for
    the questions they leave open."""
    placement = placed.placement
    kept, dropped = (
        checked(workflow, text, placement, trigger="start")
        if placement is not None and text.strip()
        else ([], [])
    )
    reused, refused = checked_reuse(
        workflow, text, placement, given, answered=frozenset(a.key for a in kept)
    )
    return kept + reused, dropped + refused


def _proposed(placed: Placed) -> int:
    placement = placed.placement
    return len(placement.answers) + len(placement.reuse) if placement is not None else 0
