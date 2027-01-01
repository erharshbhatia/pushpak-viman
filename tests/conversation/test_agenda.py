"""Agenda operations (one active, paused before queued, stated order)."""

from uuid import UUID, uuid4

from engine.conversation.agenda import (
    MAX_PAUSED,
    MAX_QUEUED,
    NextUp,
    activate,
    enqueue,
    finish,
    preempt,
    prune,
    release,
    step_aside,
    take_lane,
)
from engine.domain.conversation import ConversationState, ObjectiveAgenda

A, B, C, D = (UUID(int=n) for n in (1, 2, 3, 4))


def test_activate_a_new_objective_pauses_the_active_one() -> None:
    agenda = activate(ObjectiveAgenda(), A)
    assert agenda == ObjectiveAgenda(active=A)
    assert activate(agenda, B) == ObjectiveAgenda(active=B, paused=(A,))
    assert activate(agenda, A) is agenda


def test_activate_takes_an_objective_from_paused_or_queued() -> None:
    agenda = ObjectiveAgenda(active=A, paused=(B,), queued=(C,))
    assert activate(agenda, B) == ObjectiveAgenda(active=B, paused=(A,), queued=(C,))
    assert activate(agenda, C) == ObjectiveAgenda(active=C, paused=(B, A))


def test_preempt_pauses_the_active_objective() -> None:
    agenda = ObjectiveAgenda(active=A, queued=(C,))
    assert preempt(agenda, B) == ObjectiveAgenda(active=B, paused=(A,), queued=(C,))


def test_enqueue_keeps_the_stated_order_and_skips_known_ids() -> None:
    agenda = ObjectiveAgenda(active=A, queued=(B,))
    assert enqueue(agenda, [C, A, B, D, C]) == ObjectiveAgenda(active=A, queued=(B, C, D))


def test_finish_the_active_one_names_the_newest_pause_first() -> None:
    agenda = ObjectiveAgenda(active=A, paused=(B, C), queued=(D,))
    remaining, up = finish(agenda, A)
    assert remaining == ObjectiveAgenda(paused=(B, C), queued=(D,))
    assert up == NextUp(C, "PAUSED")


def test_finish_without_pauses_names_the_first_queued() -> None:
    remaining, up = finish(ObjectiveAgenda(active=A, queued=(C, D)), A)
    assert (remaining, up) == (ObjectiveAgenda(queued=(C, D)), NextUp(C, "QUEUED"))
    assert finish(ObjectiveAgenda(active=A), A) == (ObjectiveAgenda(), None)


def test_finish_another_objective_only_removes_it() -> None:
    remaining, up = finish(ObjectiveAgenda(active=A, paused=(B,), queued=(C,)), B)
    assert (remaining, up) == (ObjectiveAgenda(active=A, queued=(C,)), None)


def test_prune_drops_objectives_that_ended_in_the_background() -> None:
    agenda = ObjectiveAgenda(active=A, paused=(B, C), queued=(D,))
    assert prune(agenda, live={C}, pending={A, B, D}) == ObjectiveAgenda(
        active=A, paused=(C,), queued=(D,)
    )
    assert prune(agenda, live=set(), pending=set()) == ObjectiveAgenda()


def test_activate_keeps_at_most_max_paused_dropping_the_oldest() -> None:
    ids = [uuid4() for _ in range(MAX_PAUSED + 2)]
    agenda = ObjectiveAgenda()
    for objective in ids:
        agenda = activate(agenda, objective)
    assert agenda.active == ids[-1]
    assert agenda.paused == tuple(ids[-1 - MAX_PAUSED : -1])


# --- an objective with the team ---------------------------------------------------


def test_an_objective_with_the_team_is_never_next_up() -> None:
    """Its run waits for a person: the bot cannot continue it, so it is not offered; another
    paused or queued objective is offered instead, and it stays paused meanwhile."""
    agenda = ObjectiveAgenda(active=A, paused=(B, C), queued=(D,))
    remaining, up = finish(agenda, A, with_team={C})
    assert (remaining, up) == (ObjectiveAgenda(paused=(B, C), queued=(D,)), NextUp(B, "PAUSED"))
    remaining, up = finish(ObjectiveAgenda(active=A, paused=(C,), queued=(D,)), A, with_team={C})
    assert (remaining, up) == (ObjectiveAgenda(paused=(C,), queued=(D,)), NextUp(D, "QUEUED"))


def test_with_nothing_else_the_objective_with_the_team_takes_the_seat_back() -> None:
    """When the workflow started meanwhile ends and nothing else waits, the objective with the
    team becomes active again, silently: its run's messages after the release are answered."""
    remaining, up = finish(ObjectiveAgenda(active=A, paused=(B, C)), A, with_team={B, C})
    assert (remaining, up) == (ObjectiveAgenda(active=C, paused=(B,)), None)


def test_dropping_the_last_queued_objective_seats_the_one_with_the_team() -> None:
    """The customer declined the queued objective offered next: nothing else is active."""
    remaining, up = finish(ObjectiveAgenda(paused=(B,), queued=(D,)), D, with_team={B})
    assert (remaining, up) == (ObjectiveAgenda(active=B), None)
    untouched = ObjectiveAgenda(active=A, paused=(B,), queued=(D,))
    assert finish(untouched, D, with_team={B}) == (ObjectiveAgenda(active=A, paused=(B,)), None)


# --- the background lane -------------------------------------------------------


def test_the_first_new_objective_takes_the_free_lane_the_next_is_queued() -> None:
    agenda, took = take_lane(ObjectiveAgenda(active=A), B)
    assert (agenda, took) == (ObjectiveAgenda(active=A, background=B), True)
    agenda, took = take_lane(agenda, C)
    assert (agenda, took) == (ObjectiveAgenda(active=A, background=B, queued=(C,)), False)


def test_an_objective_already_on_the_agenda_never_takes_the_lane() -> None:
    agenda = ObjectiveAgenda(active=A, paused=(B,), queued=(C,))
    for known in (A, B, C):
        assert take_lane(agenda, known) == (agenda, False)


def test_the_lane_is_bounded_by_the_queue_limit_once_taken() -> None:
    agenda = ObjectiveAgenda(active=A, background=B)
    for _ in range(MAX_QUEUED + 2):
        agenda, _ = take_lane(agenda, uuid4())
    assert agenda.background == B
    assert len(agenda.queued) == MAX_QUEUED


def test_enqueue_skips_the_background_objective() -> None:
    agenda = ObjectiveAgenda(active=A, background=B)
    assert enqueue(agenda, [B, C]) == ObjectiveAgenda(active=A, background=B, queued=(C,))


def test_when_the_front_ends_the_background_takes_its_seat_with_nothing_next_up() -> None:
    """No "shall we?"; paused and queued objectives wait as before."""
    agenda = ObjectiveAgenda(active=A, background=B, paused=(C,), queued=(D,))
    remaining, up = finish(agenda, A)
    assert (remaining, up) == (ObjectiveAgenda(active=B, paused=(C,), queued=(D,)), None)


def test_a_front_replaced_at_once_leaves_the_background_in_its_lane() -> None:
    remaining, up = finish(ObjectiveAgenda(active=A, background=B), A, promote=False)
    assert (remaining, up) == (ObjectiveAgenda(background=B), None)
    assert activate(remaining, C) == ObjectiveAgenda(active=C, background=B)


def test_the_background_ending_only_frees_the_lane() -> None:
    agenda = ObjectiveAgenda(active=A, background=B, queued=(C,))
    assert finish(agenda, B) == (ObjectiveAgenda(active=A, queued=(C,)), None)


def test_now_pauses_the_front_and_keeps_the_background() -> None:
    agenda = ObjectiveAgenda(active=A, background=B)
    assert preempt(agenda, C) == ObjectiveAgenda(active=C, background=B, paused=(A,))


def test_activating_the_background_objective_brings_it_to_the_front() -> None:
    agenda = ObjectiveAgenda(active=A, background=B)
    assert activate(agenda, B) == ObjectiveAgenda(active=B, paused=(A,))


def test_release_and_step_aside() -> None:
    agenda = ObjectiveAgenda(active=A, background=B, paused=(C,))
    assert release(agenda, B) == ObjectiveAgenda(active=A, paused=(C,))
    assert release(agenda, B, queue=True) == ObjectiveAgenda(active=A, paused=(C,), queued=(B,))
    assert release(agenda, C) is agenda
    assert step_aside(agenda, B) == ObjectiveAgenda(active=A, paused=(C, B))


def test_prune_keeps_the_background_while_live_or_pending() -> None:
    agenda = ObjectiveAgenda(active=A, background=B)
    assert prune(agenda, live={A, B}, pending=set()) == agenda
    assert prune(agenda, live={A}, pending={B}) == agenda
    assert prune(agenda, live={A}, pending=set()) == ObjectiveAgenda(active=A)


def test_states_saved_before_the_lane_load_with_none() -> None:
    state = ConversationState.model_validate(
        {
            "contact": {"id": str(A), "channel": "cli", "user_key": "1"},
            "objectives": {"active": str(B), "paused": [], "queued": []},
        }
    )
    assert state.objectives.background is None
    assert state.held == ()
    dumped = state.model_dump(mode="json")
    assert dumped["objectives"]["background"] is None
