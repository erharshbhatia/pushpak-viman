"""The conversation's objective agenda: pure operations, no storage.

At most one objective is active. A request meaning "now" pauses the active one (its run stays
waiting and silent) and activates the new one; "also / after this" queues objectives in the
stated order. When the active objective ends, the next one up is the newest paused objective,
else the first queued one; the caller asks the customer about it before activating it.

An objective "with the team" (its run waits for a person nobody picked up yet) is
never next up: the bot cannot continue it. While another objective runs it stays paused; when
nothing else is active or next up it takes the active seat back, silently, so its run's
messages after the release are answered as today.

Two lanes: beside the active (front) objective, one `background` objective may
run until it needs the customer. When the front objective ends, the background one takes its
seat at once (no "shall we?"); nothing is next up then. Paused and queued
objectives keep the rules above.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from engine.domain.conversation import (
    MAX_PAUSED_OBJECTIVES,
    MAX_QUEUED_OBJECTIVES,
    ObjectiveAgenda,
)

MAX_PAUSED = MAX_PAUSED_OBJECTIVES
"""Paused objectives kept, newest last; the oldest drops off (its run stays as it is and can
still be resumed by asking for it)."""
MAX_QUEUED = MAX_QUEUED_OBJECTIVES


@dataclass(frozen=True, slots=True)
class NextUp:
    objective: UUID
    kind: Literal["PAUSED", "QUEUED"]


def activate(agenda: ObjectiveAgenda, objective: UUID) -> ObjectiveAgenda:
    """Make `objective` (queued, paused, in the background, or new) the active one; the
    previous active one is paused (newest pause last, at most `MAX_PAUSED`). The background
    objective stays in its lane unless it is the one activated."""
    if agenda.active == objective:
        return agenda
    paused = _without(agenda.paused, objective)
    if agenda.active is not None:
        paused = (*paused, agenda.active)[-MAX_PAUSED:]
    return ObjectiveAgenda(
        active=objective,
        background=None if agenda.background == objective else agenda.background,
        paused=paused,
        queued=_without(agenda.queued, objective),
    )


def take_lane(agenda: ObjectiveAgenda, objective: UUID) -> tuple[ObjectiveAgenda, bool]:
    """Put a new objective in the background lane when it is free; else it is
    queued as today. True when it took the lane. An objective already on the agenda is left
    where it is."""
    known = {agenda.active, agenda.background, *agenda.paused, *agenda.queued}
    if objective in known:
        return agenda, False
    if agenda.background is not None:
        return enqueue(agenda, [objective]), False
    return agenda.model_copy(update={"background": objective}), True


def release(agenda: ObjectiveAgenda, objective: UUID, *, queue: bool = False) -> ObjectiveAgenda:
    """Free the background lane of `objective` (its run ended, or it never started); with
    `queue`, it waits in the queue as a request kept for after (a start that failed)."""
    if agenda.background != objective:
        return agenda
    freed = agenda.model_copy(update={"background": None})
    return enqueue(freed, [objective]) if queue else freed


def step_aside(agenda: ObjectiveAgenda, objective: UUID) -> ObjectiveAgenda:
    """The background run was handed to the team: it leaves the lane and is paused, as an
    objective with the team is."""
    if agenda.background != objective:
        return agenda
    paused = (*_without(agenda.paused, objective), objective)[-MAX_PAUSED:]
    return agenda.model_copy(update={"background": None, "paused": paused})


def preempt(agenda: ObjectiveAgenda, objective: UUID) -> ObjectiveAgenda:
    """A new objective wanted "now": the active one is paused and `objective` becomes active."""
    return activate(agenda, objective)


def enqueue(agenda: ObjectiveAgenda, objectives: Sequence[UUID]) -> ObjectiveAgenda:
    """Queue objectives ("also", "after this") in the stated order, skipping any already on
    the agenda; at most `MAX_QUEUED` wait (later ones are not queued)."""
    known = {agenda.active, agenda.background, *agenda.paused, *agenda.queued}
    added: list[UUID] = []
    for objective in objectives:
        if objective not in known:
            known.add(objective)
            added.append(objective)
    return agenda.model_copy(update={"queued": (*agenda.queued, *added)[:MAX_QUEUED]})


def finish(
    agenda: ObjectiveAgenda,
    objective: UUID,
    *,
    with_team: Collection[UUID] = (),
    promote: bool = True,
) -> tuple[ObjectiveAgenda, NextUp | None]:
    """Take `objective` off the agenda. When it was the active one and a background objective
    runs, that one becomes active and nothing is next up; `promote=False`
    (something else starts at once) leaves it in its lane. Otherwise, when it was the active
    one, also say which objective is next up (the newest paused one not `with_team`, else the
    first queued one); nothing is activated. With nothing active and nothing next up, the
    newest paused objective that is `with_team` becomes active again."""
    background = None if agenda.background == objective else agenda.background
    remaining = ObjectiveAgenda(
        active=None if agenda.active == objective else agenda.active,
        background=background,
        paused=_without(agenda.paused, objective),
        queued=_without(agenda.queued, objective),
    )
    if agenda.active == objective and background is not None:
        if not promote:
            return remaining, None
        return remaining.model_copy(update={"active": background, "background": None}), None
    up: NextUp | None = None
    if agenda.active == objective:
        waiting = [o for o in remaining.paused if o not in with_team]
        if waiting:
            up = NextUp(waiting[-1], "PAUSED")
        elif remaining.queued:
            up = NextUp(remaining.queued[0], "QUEUED")
    if up is None and remaining.active is None:
        remaining = _seat_with_team(remaining, with_team)
    return remaining, up


def _seat_with_team(agenda: ObjectiveAgenda, with_team: Collection[UUID]) -> ObjectiveAgenda:
    held = [o for o in agenda.paused if o in with_team]
    if not held:
        return agenda
    return agenda.model_copy(
        update={"active": held[-1], "paused": _without(agenda.paused, held[-1])}
    )


def prune(
    agenda: ObjectiveAgenda, live: Collection[UUID], pending: Collection[UUID]
) -> ObjectiveAgenda:
    """Drop objectives that ended out of sight. `live`: objectives with a live run;
    `pending`: open objectives with no live run (not started yet, or a start that failed).
    The active and the background objective stay while live or pending; a paused one only
    while live; a queued one while live or pending."""
    keep = set(live) | set(pending)
    active = agenda.active if agenda.active in keep else None
    return ObjectiveAgenda(
        active=active,
        background=agenda.background if agenda.background in keep else None,
        paused=tuple(o for o in agenda.paused if o in live),
        queued=tuple(o for o in agenda.queued if o in keep),
    )


def _without(ids: tuple[UUID, ...], objective: UUID) -> tuple[UUID, ...]:
    return tuple(i for i in ids if i != objective)
