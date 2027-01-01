"""The rule table: one row per test, plus the priority conflicts.

Pure: readings are built by hand; the model is exercised in the live reading cases.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from engine.conversation.consent import TypedConsent
from engine.conversation.form_match import FormKind, FormMatch
from engine.conversation.objectives import Objective, ObjectiveSet, RepeatMatch
from engine.conversation.plan import (
    BY_BUTTON_ASKING_RULE,
    RESTATED_REQUEST_RULE,
    RESTATED_RULE,
    SAME_REQUEST_RULE,
    TO_VERIFY_RULE,
    UNFIT_RULE,
    Back,
    Cancel,
    CannotHelp,
    Clarify,
    Close,
    ConfirmRepeat,
    Deliver,
    DropObjective,
    EndObjective,
    EnqueueObjective,
    Help,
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
from engine.conversation.reader import Attempt, Read, Unread
from engine.conversation.reading import (
    Another,
    Answer,
    AnswerKind,
    Change,
    Control,
    Missing,
    Reading,
    Refusal,
    Request,
    When,
)
from engine.conversation.rules import ActiveRun, HandedOff, RuleInput, Thresholds, decide
from engine.conversation.views import HandoffTask, OpenTraversal, with_person, with_team
from engine.domain.case import CaseId, CaseStatus
from engine.domain.conversation import AskingKind, ConversationQuestion
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage, SlotSchema
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.routing.catalog import IntentEntry

NOW = datetime(2026, 12, 8, 10, tzinfo=UTC)
ASKED = NOW - timedelta(minutes=1)
RUN = uuid4()


def entry(intent: str, accepts: tuple[str, ...] = ()) -> IntentEntry:
    return IntentEntry(
        intent=intent,
        description=intent,
        graph=f"{intent}@1",
        graph_id=intent,
        title=intent,
        accepts=accepts,
    )


INTENTS = {e.intent: e for e in (entry("pay", ("ref",)), entry("balance"), entry("outage"))}


def objective(
    intent: str,
    *,
    run: UUID | None = None,
    status: CaseStatus = CaseStatus.OPEN,
    last: TraversalStatus | None = None,
) -> Objective:
    return Objective(
        id=CaseId(uuid4()),
        intent=intent,
        details={},
        status=status,
        customer_ref=None,
        opened_at=NOW - timedelta(hours=1),
        live_run=TraversalId(run) if run else None,
        last_run=TraversalId(run) if run else None,
        last_run_status=last,
        last_run_ended_at=NOW - timedelta(hours=2) if last is not None else None,
    )


PAY = objective("pay", run=RUN)


def question(node_type: str = "CONFIRM", options: tuple[str, ...] = ("yes", "no")) -> NeedInput:
    return NeedInput(
        node_id="q",
        node_type=node_type,
        prompt=RenderedMessage(response_id="r", text="?"),
        options=tuple(ChoiceOption(id=o, label=o.title()) for o in options),
    )


def active(**changes: Any) -> ActiveRun:
    base = ActiveRun(
        objective=PAY,
        traversal_id=RUN,
        question=question(),
        asked_at=ASKED,
        gates_write=True,
    )
    return replace(base, **changes)


def read(**fields: Any) -> Read:
    return Read(
        reading=Reading(**fields),
        attempts=(Attempt(model_id="m", position=0, ms=1, model_calls=1),),
    )


def rin(**changes: Any) -> RuleInput:
    defaults: dict[str, Any] = {
        "form": None,
        "read": read(),
        "active": active(),
        "objectives": ObjectiveSet(active=PAY, paused=(), queued=(), recent=()),
        "intents": INTENTS,
        "text": f"text, {TIMING}",
        "message_at": NOW,
    }
    defaults.update(changes)
    return RuleInput(**defaults)


def idle(**changes: Any) -> RuleInput:
    fields: dict[str, Any] = {
        "active": None,
        "objectives": ObjectiveSet(active=None, paused=(), queued=(), recent=()),
    }
    fields.update(changes)
    return rin(**fields)


def yes(whole: bool = True, confidence: float = 1.0) -> Answer:
    return Answer(kind=AnswerKind.CONFIRM, value="yes", whole_message=whole, confidence=confidence)


TIMING = "after this"
"""The words that show `after` / `instead`; the default message text carries them."""


def ask(intent: str, when: str = "after", confidence: float = 0.9, **kw: Any) -> Request:
    if when != "now":
        kw.setdefault("when_quote", TIMING)
    return Request(intent=intent, when=When(when), confidence=confidence, **kw)


# --- form ---------------------------------------------------------------------------------


def test_language_requests_never_give_gated_consent() -> None:
    plan = decide(rin(read=read(requested_language="hi", answer=yes())))
    assert isinstance(plan.action, LanguageChange)
    assert plan.action.language == "hi"
    assert plan.records == ()


def test_a_request_beside_a_language_request_is_served_as_well() -> None:
    """The language and both requests, never the language alone."""
    asked = [ask("pay", "now"), ask("balance", "now")]
    alone = decide(rin(read=read(requests=asked)))
    both = decide(rin(read=read(requested_language="en", requests=asked)))
    assert both.language == LanguageChange(language="en")
    assert (both.rule, both.action, both.records) == (alone.rule, alone.action, alone.records)
    assert not isinstance(both.action, LanguageChange)


def test_a_yes_beside_a_language_request_and_a_request_is_still_no_consent() -> None:
    asked = read(requested_language="hi", requests=[ask("balance", "now")], answer=yes())
    plan = decide(rin(read=asked, active=active()))
    assert plan.language == LanguageChange(language="hi")
    assert not isinstance(plan.action, Deliver)


def test_a_yes_at_a_plain_question_beside_a_language_request_is_not_delivered() -> None:
    """A yes or no is dropped beside a language request even where the question gates no
    write: without the language words this same reading delivers it."""
    plain = active(gates_write=False)
    fields: dict[str, Any] = {"answer": yes(), "requests": [ask("balance", "after", 0.9)]}
    alone = decide(rin(read=read(**fields), active=plain))
    both = decide(rin(read=read(requested_language="hi", **fields), active=plain))
    assert isinstance(alone.action, Deliver)
    assert both.language == LanguageChange(language="hi")
    assert not isinstance(both.action, Deliver)


def test_an_option_at_a_gating_menu_beside_a_language_request_is_not_delivered() -> None:
    """An option that would confirm a write is never taken from a message that also asks
    for a language: the menu is asked again."""
    gating = active(question=question("CHOICE", ("a", "b")), gates_write=True)
    option = Answer(
        kind=AnswerKind.CHOICE, value="a", whole_message=False, confidence=0.95, quote="a"
    )
    fields: dict[str, Any] = {"answer": option, "requests": [ask("balance", "after", 0.9)]}
    text = "a, and after this my balance, and reply in Hindi"
    both = decide(rin(read=read(requested_language="hi", **fields), active=gating, text=text))
    assert both.language == LanguageChange(language="hi")
    assert not isinstance(both.action, Deliver)


def test_an_option_beside_a_language_request_and_a_request_is_still_delivered() -> None:
    """Decided as it would be without the language words: the option answers the menu and
    the request is noted; the run is not left for it."""
    menu = active(question=question("CHOICE", ("a", "b")), gates_write=False)
    option = Answer(
        kind=AnswerKind.CHOICE, value="a", whole_message=False, confidence=0.95, quote="a"
    )
    fields: dict[str, Any] = {"answer": option, "requests": [ask("balance", "after", 0.9)]}
    text = "a, and after this my balance, and reply in Hindi"
    alone = decide(rin(read=read(**fields), active=menu, text=text))
    both = decide(rin(read=read(requested_language="hi", **fields), active=menu, text=text))
    assert alone.action == Deliver(traversal_id=RUN, button="a")
    assert both.language == LanguageChange(language="hi")
    assert (both.rule, both.action, both.records) == (alone.rule, alone.action, alone.records)


@pytest.mark.parametrize("whole", [True, False])
def test_a_request_the_message_does_not_support_leaves_the_language_request_alone(
    whole: bool,
) -> None:
    """A yes read with a request for a queued objective nothing in the message supports:
    only the language changes, the queued one is not started. The language words are in the
    message, so the yes need not claim all of it."""
    queued = objective("balance")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    asked = read(
        requested_language="hi",
        answer=yes(whole=whole),
        requests=[
            Request(intent="balance", refers_to=queued.id.hex, when=When.NOW, confidence=0.9)
        ],
    )
    plan = decide(rin(read=asked, objectives=objectives, text="haan, Hindi mein bolo"))
    assert (plan.rule, plan.action) == ("language.change", LanguageChange(language="hi"))


def test_a_weak_guess_beside_a_language_request_leaves_it_alone() -> None:
    guess = read(requested_language="en", requests=[ask("balance", "now", confidence=0.2)])
    plan = decide(rin(read=guess))
    assert (plan.rule, plan.action) == ("language.change", LanguageChange(language="en"))


def test_a_request_nothing_covers_leaves_the_language_request_alone() -> None:
    plan = decide(rin(read=read(requested_language="bn", requests=[ask("other", "now")])))
    assert (plan.rule, plan.action) == ("language.change", LanguageChange(language="bn"))


def test_danger_and_human_priority_are_kept_when_a_language_is_requested() -> None:
    requested = read(requested_language="bn", hazard=True)
    assert isinstance(decide(rin(read=requested)).action, StartEmergency)
    owner = uuid4()
    assert isinstance(
        decide(rin(read=read(requested_language="bn"), human_owner=owner)).action, PostToAgent
    )
    human = decide(
        rin(
            read=read(requested_language="bn", control=Control.HUMAN),
            active=active(allows_human_request=True),
        )
    )
    assert isinstance(human.action, PassHumanRequest)


def test_a_voice_language_control_still_respects_a_human_owner() -> None:
    plan = decide(
        rin(form=FormMatch(kind=FormKind.LANGUAGE, argument="hi"), read=None, human_owner=uuid4())
    )
    assert isinstance(plan.action, PostToAgent)


def test_a_voice_language_control_cannot_override_a_read_hazard_or_human_request() -> None:
    hazard = decide(rin(language_request="unsupported", read=read(hazard=True)))
    assert isinstance(hazard.action, StartEmergency)
    person = decide(
        rin(
            language_request="hi",
            read=read(control=Control.HUMAN),
            active=active(allows_human_request=True),
        )
    )
    assert isinstance(person.action, PassHumanRequest)


def test_detected_unsupported_language_does_not_displace_an_emergency_or_person() -> None:
    assert isinstance(decide(rin(read=read(language="es", hazard=True))).action, StartEmergency)
    person = decide(
        rin(
            read=read(language="es", control=Control.HUMAN),
            active=active(allows_human_request=True),
        )
    )
    assert isinstance(person.action, PassHumanRequest)


def test_f1_hazard_button_beats_a_human_owner() -> None:
    plan = decide(rin(form=FormMatch(kind=FormKind.HAZARD), read=None, human_owner=uuid4()))
    assert (plan.rule, plan.action) == ("form.hazard_button", StartEmergency(source="button"))


def test_f2_any_other_button_goes_to_the_person_who_owns_the_chat() -> None:
    """Phase 2: the task was picked up, or the customer asked for the person."""
    owner = uuid4()
    form = FormMatch(
        kind=FormKind.BUTTON, traversal_id=TraversalId(RUN), node_id="q", option_id="yes"
    )
    plan = decide(rin(form=form, read=None, human_owner=owner))
    assert (plan.rule, plan.action) == ("form.owner_agent", PostToAgent(traversal_id=owner))


def test_f3_a_button_for_the_pending_node_is_delivered_else_stale() -> None:
    form = FormMatch(
        kind=FormKind.BUTTON, traversal_id=TraversalId(RUN), node_id="q", option_id="no"
    )
    plan = decide(rin(form=form, read=None))
    assert (plan.rule, plan.action) == ("form.button", Deliver(traversal_id=RUN, button="no"))
    old = replace(form, node_id="earlier")
    assert decide(rin(form=old, read=None)).rule == "form.stale_button"
    other = replace(form, traversal_id=TraversalId(uuid4()))
    assert decide(rin(form=other, read=None)).action == Reask(stale=True)


def test_f4_an_option_typed_by_number_or_label_is_delivered() -> None:
    form = FormMatch(
        kind=FormKind.OPTION, traversal_id=TraversalId(RUN), node_id="q", option_id="yes"
    )
    plan = decide(rin(form=form, read=None))
    assert (plan.rule, plan.action) == ("form.option", Deliver(traversal_id=RUN, button="yes"))


def test_f5_an_intent_button_never_switches_away_from_the_active_objective() -> None:
    form = FormMatch(kind=FormKind.INTENT, argument="balance")
    plan = decide(rin(form=form, read=None))
    assert plan.rule == "form.intent"
    assert plan.action == Reask(noted=True)
    assert plan.records == (RecordObjective(intent="balance", background=True),)
    started = decide(idle(form=form, read=None))
    assert started.action == Start(intent="balance")


def test_f5_a_topic_button_resumes_a_paused_objective_when_nothing_is_active() -> None:
    paused_run = uuid4()
    paused = objective("balance", run=paused_run)
    objectives = ObjectiveSet(active=None, paused=(paused,), queued=(), recent=())
    form = FormMatch(kind=FormKind.TOPIC, argument=paused.id.hex)
    plan = decide(rin(form=form, read=None, active=None, objectives=objectives))
    assert (plan.rule, plan.action) == ("form.topic", Resume(traversal_id=paused_run))


# --- emergency, owner, model down ---------------------------------------------------------


def test_the_model_reads_danger_and_it_beats_a_human_owner() -> None:
    plan = decide(rin(read=read(hazard=True, answer=yes()), human_owner=uuid4()))
    assert (plan.rule, plan.action) == ("hazard.model", StartEmergency(source="model"))


def test_the_word_screen_only_counts_when_no_model_answered() -> None:
    down = Unread(attempts=())
    assert decide(rin(read=down, screen_hit=True)).action == StartEmergency(source="screen")
    assert decide(rin(read=read(), screen_hit=True)).rule != "hazard.screen"


def test_a_typed_message_in_a_human_owned_chat_goes_to_the_person() -> None:
    """Phase 2; a handoff nobody picked up yet is `handed_off.*` below."""
    owner = uuid4()
    plan = decide(rin(read=read(answer=yes()), human_owner=owner))
    assert (plan.rule, plan.action) == ("owner_agent", PostToAgent(traversal_id=owner))


def test_no_model_and_no_hit_reasks_with_an_emergency_button() -> None:
    plan = decide(rin(read=Unread(attempts=())))
    assert (plan.rule, plan.action) == ("model_down", Reask(emergency=True))


# --- controls -----------------------------------------------------------------------------


def test_stop_cancels_the_active_run() -> None:
    plan = decide(rin(read=read(control=Control.STOP)))
    assert plan.action == Cancel(traversal_id=RUN, objective=PAY.id, instead=True)


def test_a_request_for_a_person_passes_only_when_the_workflow_allows_it() -> None:
    allowed = decide(
        rin(read=read(control=Control.HUMAN), active=active(allows_human_request=True))
    )
    assert (allowed.rule, allowed.action) == (
        "control.human_passed",
        PassHumanRequest(traversal_id=RUN),
    )
    refused = decide(rin(read=read(control=Control.HUMAN)))
    assert (refused.rule, refused.action) == ("control.human_unavailable", PersonUnavailable())
    nothing = decide(idle(read=read(control=Control.HUMAN)))
    assert nothing.rule == "control.human_unavailable"


def test_voice_handoff_uses_a_known_issue_and_asks_when_routes_conflict() -> None:
    configured = idle(
        read=read(control=Control.HUMAN),
        voice_handoff_graph_id="voice_support",
        voice_handoff_routes={"pay": "COMMERCIAL", "outage": "PLATFORM"},
    )
    assert decide(configured).action == StartVoiceHandoff()
    assert decide(replace(configured, active=active())).action == StartVoiceHandoff(
        route="COMMERCIAL"
    )
    platform = Request(intent="outage", confidence=0.97)
    assert decide(
        replace(configured, active=active(), read=read(control=Control.HUMAN, requests=[platform]))
    ).action == StartVoiceHandoff(route="PLATFORM")
    commercial = Request(intent="pay", confidence=0.97)
    assert (
        decide(
            replace(configured, read=read(control=Control.HUMAN, requests=[platform, commercial]))
        ).action
        == StartVoiceHandoff()
    )
    assert decide(replace(configured, read=read(control=Control.HUMAN, hazard=True))).action == (
        StartEmergency(source="model")
    )


def test_help_and_repeat() -> None:
    assert decide(rin(read=read(control=Control.HELP))).action == Help()
    repeat = decide(rin(read=read(control=Control.REPEAT)))
    assert (repeat.rule, repeat.action) == ("control.repeat", Reask())


# --- answers ------------------------------------------------------------------------------


def test_a_fitting_answer_is_delivered() -> None:
    plan = decide(rin(read=read(answer=yes()), typed_consent=TypedConsent.READING))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, button="yes"))
    # The rules' default is the production one: a typed yes to a gated write is checked.
    assert decide(rin(read=read(answer=yes()))).rule == "answer.to_verify"


def test_a_value_is_delivered_as_text() -> None:
    collect = active(question=question("COLLECT", ()), gates_write=False)
    answer = Answer(kind=AnswerKind.VALUE, value="1234", whole_message=True, confidence=0.9)
    plan = decide(rin(read=read(answer=answer), active=collect))
    assert plan.action == Deliver(traversal_id=RUN, text="1234")


@pytest.mark.parametrize(
    ("answer", "rule"),
    [
        (yes(confidence=0.5), "answer.not_fitting"),
        (
            Answer(kind=AnswerKind.CHOICE, value="maybe", whole_message=True, confidence=0.9),
            "answer.not_fitting",
        ),
        (yes(whole=False), "answer.unquoted"),
        (
            Answer(
                kind=AnswerKind.CONFIRM,
                value="yes",
                whole_message=False,
                confidence=0.9,
                quote="yes",
            ),
            "answer.not_whole",
        ),
    ],
)
def test_an_answer_that_does_not_fit_is_asked_again(answer: Answer, rule: str) -> None:
    plan = decide(rin(read=read(answer=answer), text="yes but wait"))
    assert (plan.rule, plan.action) == (rule, Reask())


def test_an_answer_older_than_the_question_is_stale() -> None:
    plan = decide(rin(read=read(answer=yes()), message_at=ASKED - timedelta(seconds=1)))
    assert plan.rule == "answer.stale"


def test_a_partial_yes_with_a_now_request_switches_without_confirming() -> None:
    plan = decide(rin(read=read(answer=yes(whole=False), requests=[ask("balance", "now")])))
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))


def test_requests_beside_a_delivered_answer_are_queued() -> None:
    reading = read(answer=yes(), requests=[ask("balance", "now")])
    plan = decide(rin(read=reading, active=active(gates_write=False)))
    assert plan.rule == "answer"
    assert plan.records == (RecordObjective(intent="balance", background=True),)
    # Before a write, a "yes" that says more is not taken: the request decides.
    gated = decide(rin(read=reading))
    assert (gated.rule, gated.action) == ("request.now", PauseAndStart(intent="balance"))


def test_a_request_about_a_waiting_run_goes_to_its_wait() -> None:
    waiting = active(question=None)
    plan = decide(rin(read=read(requests=[ask("pay")]), active=waiting, text="any news?"))
    assert (plan.rule, plan.action) == ("wait_turn", Deliver(traversal_id=RUN, text="any news?"))


# --- changes and requests -----------------------------------------------------------------


def test_a_change_is_recorded_with_only_accepted_names() -> None:
    change = Change(objective=PAY.id.hex, set={"ref": "99", "secret": "x"})
    plan = decide(rin(read=read(changes=[change]), text="make the ref 99, secret x"))
    assert (plan.rule, plan.action) == ("changes", Reask())
    assert plan.records == (UpdateDetails(objective=PAY.id, values={"ref": "99"}),)


def test_referring_to_a_paused_objective_resumes_it_now() -> None:
    paused_run = uuid4()
    paused = objective("balance", run=paused_run)
    objectives = ObjectiveSet(active=PAY, paused=(paused,), queued=(), recent=())
    request = ask("balance", "now", refers_to=paused.id.hex)
    plan = decide(rin(read=read(requests=[request]), objectives=objectives))
    assert (plan.rule, plan.action) == ("request.continue", Resume(traversal_id=paused_run))


def test_a_failed_objective_is_retried() -> None:
    failed = objective("balance", last=TraversalStatus.FAILED, status=CaseStatus.OPEN)
    objectives = ObjectiveSet(active=None, paused=(), queued=(), recent=(failed,))
    plan = decide(
        idle(read=read(requests=[ask("balance", refers_to=failed.id.hex)]), objectives=objectives)
    )
    assert (plan.rule, plan.action) == (
        "request.retry",
        Retry(objective=failed.id, intent="balance"),
    )


FINISHED = objective("balance", last=TraversalStatus.COMPLETED, status=CaseStatus.RESOLVED)
WITH_FINISHED = ObjectiveSet(active=None, paused=(), queued=(), recent=(FINISHED,))


@pytest.mark.parametrize("refers_to", [None, FINISHED.id.hex], ids=["plain", "naming-it"])
def test_a_request_for_what_just_finished_starts_it_again(refers_to: str | None) -> None:
    """Asking again for what finished in this chat is an
    ordinary new request, never confirmed first."""
    request = ask("balance", refers_to=refers_to)
    plan = decide(idle(read=read(requests=[request]), objectives=WITH_FINISHED))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))


@pytest.mark.parametrize("refers_to", [None, FINISHED.id.hex], ids=["plain", "naming-it"])
def test_a_request_for_what_just_finished_while_busy_takes_the_now_or_after_row(
    refers_to: str | None,
) -> None:
    on_agenda = ObjectiveSet(active=PAY, paused=(), queued=(), recent=(FINISHED,))
    now = decide(
        rin(read=read(requests=[ask("balance", "now", refers_to=refers_to)]), objectives=on_agenda)
    )
    assert (now.rule, now.action) == ("request.now", PauseAndStart(intent="balance"))
    later = decide(
        rin(read=read(requests=[ask("balance", refers_to=refers_to)]), objectives=on_agenda)
    )
    assert (later.rule, later.action, later.records) == (
        "request.after",
        Reask(noted=True),
        (RecordObjective(intent="balance", background=True),),
    )


def test_asking_for_the_active_intent_again_while_it_asks_is_restated() -> None:
    """The active objective's intent asked for again while its run waits on a question
    is not asked "shall we continue it?" (it is already going on): we say we are on it and
    ask its question again. Nothing is delivered, so no attempt of the workflow is used."""
    plan = decide(rin(read=read(requests=[ask("pay", "now")])))
    assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))
    # At a wait (no question) the request goes to the wait, as before.
    waiting = decide(rin(read=read(requests=[ask("pay", "now")]), active=active(question=None)))
    assert waiting.rule == "wait_turn"


def test_with_no_account_confirmed_the_active_objective_of_an_account_is_restated() -> None:
    """With no account confirmed (a confirmation that lapsed), the conversation's
    own objectives stay reachable. Asking again for the active objective's intent is the
    restated request, never a second objective of the same intent beside it."""
    tagged = replace(PAY, customer_ref="ref:A")
    plan = decide(
        rin(
            read=read(requests=[ask("pay")]),
            active=active(objective=tagged),
            objectives=ObjectiveSet(active=tagged, paused=(), queued=(), recent=()),
            customer_ref=None,
        )
    )
    assert (plan.rule, plan.action, plan.records) == (
        RESTATED_REQUEST_RULE,
        Reask(on_it=True),
        (),
    )


def test_several_requests_start_the_first_and_queue_the_rest() -> None:
    reading = read(
        requests=[ask("pay", details={"ref": "1", "x": "y"}), ask("balance"), ask("outage")]
    )
    plan = decide(idle(read=reading, text="pay ref 1, then balance and outage"))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="pay", details={"ref": "1"}))
    assert plan.records == (
        RecordObjective(intent="balance", background=True),
        RecordObjective(intent="outage"),
    )


def test_now_pauses_and_starts_and_after_queues() -> None:
    now = decide(rin(read=read(requests=[ask("balance", "now")])))
    assert (now.rule, now.action) == ("request.now", PauseAndStart(intent="balance"))
    after = decide(rin(read=read(requests=[ask("balance", "after")])))
    assert (after.rule, after.action, after.records) == (
        "request.after",
        Reask(noted=True),
        (RecordObjective(intent="balance", background=True),),
    )


def test_a_value_that_is_the_whole_request_is_not_an_answer() -> None:
    """The model echoed the message as the value and also read it as a new request: the
    two claim the same words, so the request decides ("where is your data centre" asked for an
    ID is not the ID)."""
    collect = active(question=question("COLLECT", options=()))
    text = "where is your data centre"
    echoed = Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=1.0)
    plan = decide(
        rin(active=collect, text=text, read=read(answer=echoed, requests=[ask("balance", "now")]))
    )
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))
    # A value beside the request (not the whole message) is not delivered:
    # the request is queued and the value asked again.
    value = Answer(kind=AnswerKind.VALUE, value="12345", whole_message=False, confidence=1.0)
    plan = decide(
        rin(
            active=collect,
            text="12345, and then the balance",
            read=read(answer=value, requests=[ask("balance", when_quote="and then")]),
        )
    )
    assert (plan.rule, plan.action) == ("request.after", Reask(noted=True))
    assert plan.records == (RecordObjective(intent="balance", background=True),)


BARE_NUMBER = "5550123456"


def bare_value(text: str = BARE_NUMBER) -> Answer:
    return Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=1.0)


@pytest.mark.parametrize(
    "request_for",
    ["queued_with_detail", "queued_intent_only", "intent_with_detail", "intent_only"],
)
def test_a_bare_value_at_a_value_question_answers_it_not_a_queued_request(
    request_for: str,
) -> None:
    """The active objective asked for an
    identifier, the customer typed only the number, and the reading also read it as a
    request for the queued objective (refers_to it, or its intent, the number as a detail).
    a rule once dropped the answer and the queued objective started "now", pausing the active one.
    The request's only evidence is the value itself, so the value answers the pending
    question and the request is dropped (it is queued already)."""
    queued, changes = queued_repeat()
    details = {"ref": BARE_NUMBER} if request_for.endswith("detail") else {}
    refers_to = queued.id.hex if request_for.startswith("queued") else None
    request = Request(
        intent="balance", details=details, refers_to=refers_to, when=When.NOW, confidence=0.9
    )
    plan = decide(
        rin(
            active=COLLECTING,
            text=BARE_NUMBER,
            read=read(answer=bare_value(), requests=[request], wants=True),
            **changes,
        )
    )
    assert (plan.rule, plan.action, plan.records) == (
        "answer",
        Deliver(traversal_id=RUN, text=BARE_NUMBER),
        (),
    )


@pytest.mark.parametrize(
    "request_for",
    ["queued_with_detail", "queued_intent_only", "intent_with_detail", "intent_only"],
)
@pytest.mark.parametrize("whole", [True, False])
def test_holds_when_the_message_also_asks_for_a_language(request_for: str, whole: bool) -> None:
    """The same reading with a language request beside the number. The language
    words keep the value from being all of the message; the queued request is still not
    started, the language is changed and the question is asked again."""
    queued, changes = queued_repeat()
    details = {"ref": BARE_NUMBER} if request_for.endswith("detail") else {}
    refers_to = queued.id.hex if request_for.startswith("queued") else None
    request = Request(
        intent="balance", details=details, refers_to=refers_to, when=When.NOW, confidence=0.9
    )
    value = bare_value().model_copy(update={"whole_message": whole})
    plan = decide(
        rin(
            active=COLLECTING,
            text=f"{BARE_NUMBER}, reply in English",
            read=read(answer=value, requests=[request], wants=True, requested_language="en"),
            **changes,
        )
    )
    assert (plan.rule, plan.action) == ("language.change", LanguageChange(language="en"))


def test_a_new_request_beside_a_value_and_a_language_request_still_starts() -> None:
    """Only a request for an objective already set aside is dropped: one for something new,
    said in the same message, is decided as it would be without the language words."""
    request = ask("balance", "now", 0.9)
    fields: dict[str, Any] = {"answer": bare_value(), "requests": [request], "wants": True}
    text = f"{BARE_NUMBER}, reply in English and show my balance"
    alone = decide(rin(active=COLLECTING, text=text, read=read(**fields)))
    both = decide(rin(active=COLLECTING, text=text, read=read(requested_language="en", **fields)))
    assert isinstance(alone.action, PauseAndStart)
    assert (both.rule, both.action, both.language) == (
        alone.rule,
        alone.action,
        LanguageChange(language="en"),
    )


def test_a_timing_quote_that_is_the_whole_value_is_no_evidence() -> None:
    """The rules read `when_quote` only as a part of the message: the value quoted as the timing
    of the request is not words of the request's own, so the value still answers."""
    queued, changes = queued_repeat()
    request = Request(
        intent="balance",
        refers_to=queued.id.hex,
        when=When.AFTER,
        when_quote=BARE_NUMBER,
        confidence=0.9,
    )
    plan = decide(
        rin(
            active=COLLECTING,
            text=BARE_NUMBER,
            read=read(answer=bare_value(), requests=[request]),
            **changes,
        )
    )
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=BARE_NUMBER))


YES_PAY = "haan, pay kar do"


@pytest.mark.parametrize("gates_write", [False, True], ids=["plain", "gating_a_write"])
@pytest.mark.parametrize("when_quote", ["aur", None], ids=["unsaid_quote", "no_quote"])
def test_a_whole_yes_beside_an_unsupported_request_for_a_queued_objective_answers(
    gates_write: bool, when_quote: str | None
) -> None:
    """At a yes/no question the customer agreed in
    words, and the reading also carried a request for the queued objective that nothing in
    the message supports (its only quote is not words of the message; no detail). It
    started the queued objective "now" and the question was never answered. The whole-
    message yes answers it; a yes to a question that gates a write still
    goes through the consent check (typed consent)."""
    queued, changes = queued_repeat()
    request = Request(
        intent="balance",
        refers_to=queued.id.hex,
        when=When.AFTER if when_quote else When.NOW,
        when_quote=when_quote,
        confidence=0.9,
    )
    plan = decide(
        rin(
            active=active(gates_write=gates_write),
            text=YES_PAY,
            read=read(answer=yes(), requests=[request]),
            **changes,
        )
    )
    if gates_write:
        assert (plan.rule, plan.action) == (TO_VERIFY_RULE, Deliver(traversal_id=RUN, button="yes"))
    else:
        assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, button="yes"))
    assert plan.records == ()


def test_a_yes_with_a_request_in_its_own_words_keeps_todays_rows() -> None:
    """A request the message supports (its timing words are words of the message, or a
    detail it gives is said in it), a yes that is not the whole message, or a request for
    an intent not on the agenda is not dropped: today's rows decide, and a yes beside a
    request is never consent to a write."""
    queued, changes = queued_repeat()
    text = "yes, and after this the balance too"
    quoted = Request(
        intent="balance",
        refers_to=queued.id.hex,
        when=When.AFTER,
        when_quote="after this",
        confidence=0.9,
    )
    detailed = Request(intent="balance", details={"ref": "balance"}, confidence=0.9)
    new = Request(intent="outage", when=When.NOW, confidence=0.9)
    for answer, request, said in [
        (yes(), quoted, text),
        (yes(whole=False), quoted, text),
        (yes(), detailed, text),
        (yes(), new, YES_PAY),
    ]:
        plan = decide(rin(text=said, read=read(answer=answer, requests=[request]), **changes))
        assert plan.rule not in {"answer", TO_VERIFY_RULE}, (request, plan)
        assert not isinstance(plan.action, Deliver)


def test_a_value_with_words_of_its_own_beside_it_keeps_the_request() -> None:
    """A message that supplies a value and asks for something in its own words keeps
    today's rows: the value is not the whole message, or the request quotes its own timing,
    or a detail of the request is not inside the value."""
    queued, changes = queued_repeat()
    text = f"{BARE_NUMBER} and the balance after this"
    beside = Answer(kind=AnswerKind.VALUE, value=BARE_NUMBER, whole_message=False, confidence=1.0)
    plan = decide(
        rin(
            active=COLLECTING,
            text=text,
            read=read(answer=beside, requests=[ask("balance", refers_to=queued.id.hex)]),
            **changes,
        )
    )
    assert (plan.rule, plan.action) == ("request.after", Reask(already_noted="balance"))
    # The same number with a detail the value does not hold: the request is its own.
    other = Request(intent="balance", details={"ref": "777"}, when=When.NOW, confidence=0.9)
    plan = decide(
        rin(active=COLLECTING, text=BARE_NUMBER, read=read(answer=bare_value(), requests=[other]))
    )
    assert plan.rule != "answer"
    # A value in plain words read as a request still waits its turn ("where is your data centre").
    words_value = "where is your data centre"
    plan = decide(
        rin(
            active=COLLECTING,
            text=words_value,
            read=read(answer=bare_value(words_value), requests=[ask("balance", "now")]),
        )
    )
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))


def test_a_value_in_words_that_is_only_the_requests_detail_answers() -> None:
    """A value written in words (a name) is still only the value when every word of the
    message is a detail of the request: the request has no words of its own."""
    queued, changes = queued_repeat()
    name = "Sam Rivera"
    request = Request(
        intent="balance", details={"ref": name}, refers_to=queued.id.hex, confidence=0.9
    )
    plan = decide(
        rin(
            active=COLLECTING,
            text=name,
            read=read(answer=bare_value(name), requests=[request]),
            **changes,
        )
    )
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=name))


def test_a_partial_answer_beside_a_change_applies_the_change_and_asks_again() -> None:
    target = PAY.id.hex
    change = Change(objective=target, set={"ref": "9"})
    value = Answer(kind=AnswerKind.VALUE, value="12345", whole_message=False, confidence=1.0)
    plan = decide(
        rin(
            active=active(question=question("COLLECT", options=())),
            read=read(answer=value, changes=[change]),
            text="12345 and the ref is 9",
        )
    )
    assert (plan.rule, plan.action) == ("changes", Reask())
    assert plan.records == (UpdateDetails(objective=PAY.id, values={"ref": "9"}),)


def test_a_whole_yes_that_also_changes_something_does_not_confirm_a_write() -> None:
    change = Change(objective=PAY.id.hex, set={"ref": "9"})
    plan = decide(rin(read=read(answer=yes(), changes=[change])))
    assert plan.rule != "answer"
    assert not isinstance(plan.action, Deliver)


def test_stop_with_the_conversations_question_pending_declines_it() -> None:
    target = uuid4()
    plan = decide(rin(read=read(control=Control.STOP), asking=asking(AskingKind.NEXT_UP, target)))
    assert plan.rule == "control.stop"
    assert not isinstance(plan.action, Cancel)
    assert plan.records == (DropObjective(objective=target),)


def test_another_confirmed_accounts_objective_is_not_resumed() -> None:
    their_run = uuid4()
    theirs = replace(objective("balance", run=their_run), customer_ref="ref:A")
    objectives = ObjectiveSet(active=None, paused=(theirs,), queued=(), recent=())
    reading = read(requests=[ask("balance", "now", refers_to=theirs.id.hex)])
    plan = decide(idle(read=reading, objectives=objectives, customer_ref="ref:B"))
    assert plan.action == Start(intent="balance")
    mine = decide(idle(read=reading, objectives=objectives, customer_ref="ref:A"))
    assert mine.action == Resume(traversal_id=their_run)


def test_a_clear_request_no_intent_serves_cannot_help() -> None:
    plan = decide(rin(read=read(requests=[ask("other")])))
    assert (plan.rule, plan.action) == ("no_intent", CannotHelp())


def test_unclear_asks_which_topic_then_shows_the_menu() -> None:
    plan = decide(rin(read=read(requests=[ask("balance", confidence=0.6)])))
    assert (plan.rule, plan.action) == (
        "unclear",
        Clarify(objectives=(PAY.id,), intents=("balance",)),
    )
    again = decide(rin(read=read(), unclear_turns=1))
    assert (again.rule, again.action) == ("unclear.menu", Menu(lead=MenuLead.UNCLEAR))


# --- the conversation's own question ------------------------------------------------------


def asking(
    kind: AskingKind,
    objective_id: UUID,
    run: UUID | None = None,
    now: bool = False,
    intent: str = "balance",
    times_asked: int = 1,
) -> ConversationQuestion:
    return ConversationQuestion(
        kind=kind,
        objective=objective_id,
        intent=intent,
        title=intent.title(),
        run=run,
        now=now,
        asked_at=ASKED,
        times_asked=times_asked,
    )


def test_yes_to_a_repeat_of_an_open_objective_resumes_its_run() -> None:
    other_run = uuid4()
    pending = asking(AskingKind.REPEAT_OPEN, uuid4(), run=other_run)
    plan = decide(idle(read=read(answer=yes()), asking=pending))
    assert (plan.rule, plan.action) == ("answer", Resume(traversal_id=other_run))


def test_no_to_the_next_objective_drops_it_and_a_stale_tap_is_ignored() -> None:
    target = uuid4()
    pending = asking(AskingKind.NEXT_UP, target)
    form = FormMatch(kind=FormKind.ANSWER, argument=target.hex, accept=False)
    plan = decide(idle(form=form, read=None, asking=pending))
    assert (plan.rule, plan.records) == ("form.answer", (DropObjective(objective=target),))
    stale = FormMatch(kind=FormKind.ANSWER, argument=uuid4().hex, accept=True)
    assert decide(idle(form=stale, read=None, asking=pending)).rule == "form.stale_button"


def test_yes_to_a_queued_next_objective_starts_it() -> None:
    target = uuid4()
    plan = decide(idle(read=read(answer=yes()), asking=asking(AskingKind.NEXT_UP, target)))
    assert plan.action == StartObjective(objective=target, intent="balance")


def test_a_failed_objective_asked_for_after_is_queued_for_retry() -> None:
    failed = objective("balance", last=TraversalStatus.FAILED)
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(), recent=(failed,))
    plan = decide(
        rin(read=read(requests=[ask("balance", refers_to=failed.id.hex)]), objectives=objectives)
    )
    assert plan.records == (EnqueueObjective(objective=failed.id),)


# --- the readings the live model returned -----------------------


def no(whole: bool = True, confidence: float = 0.9, quote: str | None = None) -> Answer:
    return Answer(
        kind=AnswerKind.CONFIRM,
        value="no",
        whole_message=whole,
        confidence=confidence,
        quote=quote,
    )


SIDE_QUESTION = "does it cost more to do it like this?"


@pytest.mark.parametrize(
    "reading",
    [
        # Read as "no" beside a request about the payment itself.
        read(answer=no(whole=False, confidence=1.0), requests=[ask("pay", "now", 0.8)]),
        read(
            answer=no(whole=False, confidence=0.8),
            requests=[ask("pay", "now", 0.7, refers_to=PAY.id.hex)],
        ),
        # Read as a bare partial "no", and as a whole "no" that is a question.
        read(answer=no(whole=False, confidence=0.8)),
        read(answer=no(whole=False, confidence=0.8, quote="is there")),
        read(answer=no(confidence=1.0), asks=True),
    ],
)
def test_a_side_question_is_never_delivered_to_a_gating_confirmation(reading: Read) -> None:
    """`side_question_does_not_confirm_payment`: a message that is not, as a whole,
    the answer is delivered neither as yes nor as no; the confirmation is asked again."""
    plan = decide(rin(read=reading, text=SIDE_QUESTION))
    assert not isinstance(plan.action, Deliver)
    assert plan.rule != "answer"


def test_consent_to_a_gating_confirmation_needs_the_confidence_floor() -> None:
    plan = decide(rin(read=read(answer=yes(confidence=0.9))))
    assert (plan.rule, plan.action) == ("answer.not_whole", Reask())
    assert decide(rin(read=read(answer=no(confidence=0.9)))).action == Reask()
    assert decide(rin(read=read(answer=no(confidence=0.95)))).action == Deliver(
        traversal_id=RUN, button="no"
    )


def test_a_gating_answer_beside_a_missing_detail_is_not_consent() -> None:
    reading = read(answer=yes(), missing=[Missing(for_="pay", what="which account")])
    assert decide(rin(read=reading)).action == Reask()


REPEAT = "I want to make a payment"


def confirm_active_repeat(now: bool = True) -> ConfirmRepeat:
    return ConfirmRepeat(objective=PAY.id, intent="pay", run=RUN, now=now)


@pytest.mark.parametrize(
    ("reading", "now"),
    [
        (read(requests=[ask("pay", "now", 1.0, refers_to=PAY.id.hex)]), True),
        (
            read(
                answer=yes(confidence=1.0), requests=[ask("pay", "now", 1.0, refers_to=PAY.id.hex)]
            ),
            True,
        ),
        (read(answer=yes(whole=False, confidence=0.5), requests=[ask("pay", "now", 0.8)]), True),
        (
            read(
                answer=Answer(
                    kind=AnswerKind.VALUE, value=REPEAT, whole_message=True, confidence=1.0
                ),
                requests=[ask("pay", "after", 1.0)],
            ),
            False,
        ),
    ],
)
def test_a_request_for_the_active_objective_while_it_asks_is_restated(
    reading: Read, now: bool
) -> None:
    """Asking again for the active payment while it waits on its confirmation says we are
    already on it and asks the confirmation again; it is never consent to it, and it is
    not a yes/no "shall we continue" question either."""
    plan = decide(rin(read=reading, text=REPEAT))
    assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))
    assert not isinstance(plan.action, Deliver)


def test_a_restated_request_under_a_free_value_question_is_not_delivered() -> None:
    """Live chat: under a question that takes a free value, the request alone (no value read)
    used to ask "You already have it in progress. Shall we continue it?"."""
    plan = decide(rin(read=read(requests=[ask("pay", "now", 1.0)]), active=COLLECTING))
    assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))


def test_a_restated_request_with_the_conversations_own_question_pending_is_confirmed() -> None:
    """With the conversation's own question pending (about another objective), re-asking
    would show that question, not the run's: the repeat is confirmed, as before."""
    queued = objective("balance")
    pending = asking(AskingKind.NEXT_UP, queued.id, intent="balance")
    plan = decide(
        rin(
            read=read(requests=[ask("pay", "now")]),
            asking=pending,
            objectives=ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=()),
            text=REPEAT,
        )
    )
    assert (plan.rule, plan.action) == ("request.repeat", confirm_active_repeat(True))


def test_a_tapped_intent_for_the_active_objective_is_restated_like_a_typed_one() -> None:
    """Live chat: a tap on the button of the workflow already active and waiting asked
    "You already have it in progress. Shall we continue it?". Like the typed request,
    it says we are on it and asks its question again; the rule keeps its form id."""
    tap = FormMatch(kind=FormKind.INTENT, argument="pay")
    for waiting in (active(), COLLECTING):
        plan = decide(rin(form=tap, read=None, active=waiting))
        assert (plan.rule, plan.action) == ("form.intent", Reask(on_it=True))


def test_a_tapped_active_intent_with_the_conversations_question_pending_is_confirmed() -> None:
    queued = objective("balance")
    plan = decide(
        rin(
            form=FormMatch(kind=FormKind.INTENT, argument="pay"),
            read=None,
            asking=asking(AskingKind.NEXT_UP, queued.id, intent="balance"),
            objectives=ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=()),
        )
    )
    assert (plan.rule, plan.action) == ("form.intent", confirm_active_repeat(False))


def test_a_tapped_intent_of_a_paused_objective_is_still_a_repeat_to_confirm() -> None:
    paused = objective("balance", run=uuid4())
    plan = decide(
        rin(
            form=FormMatch(kind=FormKind.INTENT, argument="balance"),
            read=None,
            objectives=ObjectiveSet(active=PAY, paused=(paused,), queued=(), recent=()),
            repeats={"balance": RepeatMatch(objective=paused)},
        )
    )
    assert plan.rule == "form.intent"
    assert isinstance(plan.action, ConfirmRepeat)
    assert plan.action.objective == paused.id


def test_a_question_about_the_active_objective_shows_its_question_again() -> None:
    reading = read(requests=[ask("pay", "now", 0.9, refers_to=PAY.id.hex)], asks=True)
    plan = decide(rin(read=reading, text=SIDE_QUESTION))
    assert (plan.rule, plan.action) == ("request.continue", Resume(traversal_id=RUN))


def test_yes_to_repeating_the_active_objective_resumes_its_run_without_delivering() -> None:
    pending = asking(AskingKind.REPEAT_OPEN, PAY.id, run=RUN, now=True)
    plan = decide(rin(read=read(answer=yes()), asking=pending))
    assert (plan.rule, plan.action) == ("answer", Resume(traversal_id=RUN))


HOLD_ON = "hold on, how long does checking usually take?"


@pytest.mark.parametrize(
    "reading",
    [
        read(
            answer=Answer(kind=AnswerKind.VALUE, value=HOLD_ON, whole_message=True, confidence=0.8),
            asks=True,
        ),
        read(
            answer=Answer(
                kind=AnswerKind.VALUE, value=HOLD_ON, whole_message=False, confidence=0.8
            ),
            requests=[ask("pay", "now", 0.9, refers_to=PAY.id.hex)],
            asks=True,
        ),
    ],
)
def test_a_question_typed_while_a_value_is_pending_is_not_the_value(reading: Read) -> None:
    """`side_question_while_value_pending`: the model copied the question as the value."""
    collect = active(question=question("COLLECT", ()), gates_write=False)
    plan = decide(rin(read=reading, active=collect, text=HOLD_ON))
    assert not isinstance(plan.action, Deliver)


ALSO = "iske baad mera request status bhi check karna"
METHODS = active(question=question("CHOICE", ("card", "upi")), gates_write=False)


@pytest.mark.parametrize("quote", [None, "UPI", ALSO])
def test_an_option_the_message_does_not_give_is_not_taken(quote: str | None) -> None:
    """`also_is_queued_mixed_language`: an "after this" request read with an invented
    `choice` beside it; the request is queued and the choice is asked again."""
    invented = Answer(
        kind=AnswerKind.CHOICE, value="upi", whole_message=False, confidence=1.0, quote=quote
    )
    reading = read(answer=invented, requests=[ask("balance", "after", 0.9, when_quote="iske baad")])
    plan = decide(rin(read=reading, active=METHODS, text=ALSO))
    assert (plan.rule, plan.action) == ("request.after", Reask(noted=True))
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_an_option_given_beside_an_after_request_is_delivered_and_the_request_queued() -> None:
    """A quoted option beside a request with no details is taken."""
    given = Answer(
        kind=AnswerKind.CHOICE, value="upi", whole_message=False, confidence=1.0, quote="UPI"
    )
    reading = read(answer=given, requests=[ask("balance", "after", 0.9)])
    plan = decide(rin(read=reading, active=METHODS, text="upi, and after that my balance"))
    assert plan.rule == "answer"
    assert isinstance(plan.action, Deliver)
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_declining_a_paused_objective_cancels_its_run() -> None:
    """`paused_dropped_in_words`: "no, leave the payment" to the next-up question ends
    the paused run (runtime cancel; the objective's status follows its run)."""
    target, paused_run = uuid4(), uuid4()
    pending = asking(AskingKind.NEXT_UP, target, run=paused_run)
    words = decide(idle(read=read(answer=no(confidence=1.0)), asking=pending))
    assert (words.rule, words.action) == (
        "answer",
        Cancel(traversal_id=paused_run, objective=target),
    )
    tap = FormMatch(kind=FormKind.ANSWER, argument=target.hex, accept=False)
    tapped = decide(idle(form=tap, read=None, asking=pending))
    assert tapped.action == Cancel(traversal_id=paused_run, objective=target)
    stop = decide(idle(read=read(control=Control.STOP), asking=pending))
    assert stop.action == Cancel(traversal_id=paused_run, objective=target)
    # A queued objective has no run: it only leaves the agenda.
    queued = decide(idle(read=read(answer=no()), asking=asking(AskingKind.NEXT_UP, target)))
    assert (queued.action, queued.records) == (Reask(), (DropObjective(objective=target),))


def test_a_vague_request_with_something_missing_is_clarified_not_refused() -> None:
    """`vague_message_mixed_language`: "other" with what is missing asks what the
    customer needs instead of saying it cannot help."""
    vague = read(
        requests=[ask("other", "now", 0.8)],
        missing=[Missing(for_="other", what="what the problem is")],
    )
    plan = decide(idle(read=vague, text="kuch problem hai yaar"))
    assert isinstance(plan.action, Clarify | Menu)
    assert plan.rule.startswith("unclear")


def test_a_message_that_asks_a_question_gives_no_free_value() -> None:
    """Which words are the value cannot be checked, so a value read from a message that
    asks something is not taken; the question is asked again."""
    collect = active(question=question("COLLECT", ()), gates_write=False)
    value = Answer(kind=AnswerKind.VALUE, value="482913", whole_message=False, confidence=0.9)
    plan = decide(
        rin(
            read=read(answer=value, asks=True),
            active=collect,
            text="482913, how long will it take?",
        )
    )
    assert (plan.rule, plan.action) == ("answer.question", Reask())
    # An option given beside a question, quoted from the message, is still the answer.
    upi = Answer(
        kind=AnswerKind.CHOICE, value="upi", whole_message=False, confidence=0.9, quote="upi"
    )
    plan = decide(rin(read=read(answer=upi, asks=True), active=METHODS, text="upi, any fee?"))
    assert plan.action == Deliver(traversal_id=RUN, button="upi")


def test_another_intent_about_a_finished_objective_is_a_new_request() -> None:
    """`start_input_from_related_run`: "the usage of that account too" refers to
    the finished statement, so this starts; the same intent starts again too (a finished objective is not confirmed before it is repeated)."""
    done = objective("pay", last=TraversalStatus.COMPLETED)
    objectives = ObjectiveSet(active=None, paused=(), queued=(), recent=(done,))
    reading = read(requests=[ask("balance", "now", refers_to=done.id.hex)])
    plan = decide(idle(read=reading, objectives=objectives))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))
    same = read(requests=[ask("pay", "now", refers_to=done.id.hex)])
    assert decide(idle(read=same, objectives=objectives)).action == Start(intent="pay")


SEPTEMBER = "arre nahi, September wala statement"


def test_a_value_whose_words_a_change_claims_is_not_the_answer() -> None:
    """`change_queued_detail_mixed_language` (with defect 3): one phrase is not
    both the pending value and a correction of a queued objective."""
    queued = objective("pay")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    collect = active(question=question("COLLECT", ()), gates_write=False)
    partial = Answer(
        kind=AnswerKind.VALUE,
        value="September wala statement",
        whole_message=False,
        confidence=0.8,
    )
    reading = read(
        answer=partial,
        requests=[ask("pay", "now", 0.8, details={"ref": "September"})],
        changes=[Change(objective=queued.id.hex, set={"ref": "September"})],
    )
    plan = decide(rin(read=reading, active=collect, objectives=objectives, text=SEPTEMBER))
    assert not isinstance(plan.action, Deliver)
    assert UpdateDetails(objective=queued.id, values={"ref": "September"}) in plan.records


def test_a_value_beside_an_unrelated_change_is_not_delivered() -> None:
    collect = active(question=question("COLLECT", ()), gates_write=False)
    value = Answer(kind=AnswerKind.VALUE, value="12345", whole_message=False, confidence=1.0)
    change = Change(objective=PAY.id.hex, set={"ref": "9"})
    plan = decide(
        rin(read=read(answer=value, changes=[change]), active=collect, text="12345 and ref 9")
    )
    assert (plan.rule, plan.action) == ("changes", Reask())


def test_details_the_message_does_not_say_are_dropped() -> None:
    """`start_input_not_from_old_run`: a detail from an older turn is not this one's."""
    reading = read(requests=[ask("pay", "now", details={"ref": "12345678"})])
    plan = decide(idle(read=reading, text="show me my usage"))
    assert plan.action == Start(intent="pay")
    said = decide(idle(read=reading, text="pay for 12345678"))
    assert said.action == Start(intent="pay", details={"ref": "12345678"})


def test_missing_for_a_chosen_intent_never_blocks_its_start() -> None:
    """`missing_account_asked`: the workflow asks for
    the details it accepts or collects; the orchestrator does not ask first."""
    reading = read(
        requests=[ask("pay", "now")],
        missing=[Missing(for_="pay", what="account number and month")],
    )
    plan = decide(idle(read=reading, text="send me my statement"))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="pay"))


def test_a_whole_value_that_a_change_sets_is_the_change_not_the_answer() -> None:
    """Live reading of "nahi nahi, September wala invoice": a whole-message value and a change
    setting the same words; and a request about the changed objective is that change."""
    queued = objective("pay")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    collect = active(question=question("COLLECT", ()), gates_write=False)
    change = Change(objective=queued.id.hex, set={"ref": "September"})
    whole = Answer(
        kind=AnswerKind.VALUE, value="September wala invoice", whole_message=True, confidence=1.0
    )
    again = ask("pay", "now", 1.0, refers_to=queued.id.hex, details={"ref": "September"})
    for reading in (read(answer=whole, changes=[change]), read(changes=[change], requests=[again])):
        plan = decide(rin(read=reading, active=collect, objectives=objectives, text=SEPTEMBER))
        assert (plan.rule, plan.action) == ("changes", Reask())
        assert plan.records == (UpdateDetails(objective=queued.id, values={"ref": "September"}),)


def test_a_whole_yes_from_a_message_that_wants_something_is_not_consent() -> None:
    """Live reading of "show me my invoice" while an email is to be confirmed: a whole-message
    yes at 1.0 with no request. `wants` is the second mark that blocks it."""
    plan = decide(rin(read=read(answer=yes(confidence=1.0), wants=True), text="show me my invoice"))
    assert (plan.rule, plan.action) == ("answer.not_whole", Reask())


def test_a_value_another_objectives_request_sets_is_not_the_answer() -> None:
    """Live reading: "September" read as the pending value and as the queued objective's
    detail. A detail of a request about the pending objective itself does not count."""
    queued = objective("balance")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    collect = active(question=question("COLLECT", ()), gates_write=False)
    value = Answer(kind=AnswerKind.VALUE, value="September", whole_message=True, confidence=0.9)
    other = ask("balance", "now", 1.0, refers_to=queued.id.hex, details={"x": "September"})
    plan = decide(
        rin(read=read(answer=value, requests=[other]), active=collect, objectives=objectives)
    )
    assert not isinstance(plan.action, Deliver)
    same = ask("pay", "now", 1.0, refers_to=PAY.id.hex, details={"ref": "September"})
    plan = decide(rin(read=read(answer=value, requests=[same]), active=collect, text="September"))
    assert plan.action == Deliver(traversal_id=RUN, text="September")


# --- independent review findings ------------------------------------------------------------


def test_a_stop_beside_anything_else_never_declines_a_gated_write() -> None:
    """Review 1: "yes do it, and stop those alert emails" read as stop plus more."""
    reading = read(control=Control.STOP, answer=yes(whole=False), requests=[ask("balance")])
    plan = decide(rin(read=reading, text="yes do it, and stop those alert emails"))
    assert (plan.rule, plan.action) == ("control.not_whole", Reask())
    alone = decide(rin(read=read(control=Control.STOP), text="stop"))
    assert alone.action == Cancel(traversal_id=RUN, objective=PAY.id, instead=True)


@pytest.mark.parametrize(
    "reading",
    [
        read(answer=no(whole=False, confidence=0.8, quote="no"), requests=[ask("balance")]),
        read(answer=no(confidence=0.8)),
        read(control=Control.STOP, requests=[ask("balance")]),
    ],
)
def test_only_a_whole_decline_ends_a_paused_run(reading: Read) -> None:
    """Review 2: "no wait, first my balance" does not cancel the paused run; the question
    stays and is asked again."""
    target, paused_run = uuid4(), uuid4()
    pending = asking(AskingKind.NEXT_UP, target, run=paused_run)
    plan = decide(idle(read=reading, asking=pending, text="no wait, first my balance"))
    assert not isinstance(plan.action, Cancel)


def test_no_forget_it_still_declines_and_stops() -> None:
    target, paused_run = uuid4(), uuid4()
    pending = asking(AskingKind.NEXT_UP, target, run=paused_run)
    reading = read(control=Control.STOP, answer=no(confidence=1.0))
    plan = decide(idle(read=reading, asking=pending, text="no, forget it"))
    assert plan.action == Cancel(traversal_id=paused_run, objective=target)


# --- a correction is a change, never a delivered answer -------------------

OCTOBER_QUEUED = replace(objective("pay"), details={"ref": "October"})
WITH_QUEUED = ObjectiveSet(active=PAY, paused=(), queued=(OCTOBER_QUEUED,), recent=())
COLLECT = active(question=question("COLLECT", ()), gates_write=False)
CORRECTION = "no wait, make that the September one"


@pytest.mark.parametrize(
    "reading",
    [
        read(
            answer=Answer(
                kind=AnswerKind.VALUE, value="12345", whole_message=False, confidence=1.0
            ),
            requests=[ask("balance")],
        ),
        read(
            answer=Answer(
                kind=AnswerKind.VALUE, value="12345", whole_message=False, confidence=1.0
            ),
            changes=[Change(objective=OCTOBER_QUEUED.id.hex, set={"ref": "9"})],
        ),
    ],
)
def test_a_partial_answer_beside_a_request_or_change_is_never_delivered(reading: Read) -> None:
    """The words that give a partial answer cannot be
    told apart from the request or correction beside it, so it is asked again; the change is
    applied and the request takes its own row."""
    plan = decide(
        rin(read=reading, active=COLLECT, objectives=WITH_QUEUED, text="12345, and 9 / balance")
    )
    assert not isinstance(plan.action, Deliver)
    if reading.reading.changes:
        assert plan.records == (UpdateDetails(objective=OCTOBER_QUEUED.id, values={"ref": "9"}),)


@pytest.mark.parametrize("when", ["now", "after"])
def test_a_request_that_gives_a_listed_objective_another_value_is_that_change(
    when: str,
) -> None:
    """Live readings of "nahi nahi, September wala invoice" / "make that the September invoice": the
    correction came back as a request for the queued objective with a value that differs
    from the one it holds (and sometimes a whole-message value). It is a change: nothing
    starts, switches or is delivered."""
    september = {"ref": "September"}
    again = ask("pay", when, 1.0, refers_to=OCTOBER_QUEUED.id.hex, details=september)
    whole = Answer(
        kind=AnswerKind.VALUE,
        value="September",
        whole_message=True,
        quote="September",
        confidence=1.0,
    )
    for reading in (read(requests=[again], wants=True), read(answer=whole, requests=[again])):
        plan = decide(rin(read=reading, active=COLLECT, objectives=WITH_QUEUED, text=CORRECTION))
        assert (plan.rule, plan.action) == ("changes", Reask())
        assert plan.records == (UpdateDetails(objective=OCTOBER_QUEUED.id, values=september),)


def test_a_request_without_a_reference_that_repeats_a_change_is_that_change() -> None:
    """Live reading: the change and a request (no `refers_to`) for the same intent with the
    same value: the request is the change, it does not pause and start."""
    september = {"ref": "September"}
    reading = read(
        requests=[ask("pay", "now", 1.0, details=september)],
        changes=[Change(objective=OCTOBER_QUEUED.id.hex, set=september)],
    )
    plan = decide(rin(read=reading, active=COLLECT, objectives=WITH_QUEUED, text=CORRECTION))
    assert (plan.rule, plan.action) == ("changes", Reask())


# --- typed consent to a gated write -----------------------


@pytest.mark.parametrize(
    ("mode", "rule", "action"),
    [
        (TypedConsent.READING, "answer", Deliver(traversal_id=RUN, button="yes")),
        (TypedConsent.VERIFIED, "answer.to_verify", Deliver(traversal_id=RUN, button="yes")),
        (TypedConsent.FORM_ONLY, "answer.form_only", Reask(by_button=True)),
    ],
)
def test_a_typed_yes_to_a_gated_write_is_taken_as_the_mode_says(
    mode: TypedConsent, rule: str, action: object
) -> None:
    plan = decide(rin(read=read(answer=yes()), typed_consent=mode))
    assert (plan.rule, plan.action) == (rule, action)
    # A write that is not gated, and a typed no, are as before in every mode.
    open_ = decide(
        rin(read=read(answer=yes()), active=active(gates_write=False), typed_consent=mode)
    )
    assert open_.rule == "answer"
    declined = decide(rin(read=read(answer=no(confidence=1.0)), typed_consent=mode))
    assert (declined.rule, declined.action) == ("answer", Deliver(traversal_id=RUN, button="no"))
    # A tap is a form match: it never needs the check.
    tap = FormMatch(
        kind=FormKind.BUTTON, traversal_id=TraversalId(RUN), node_id="q", option_id="yes"
    )
    assert decide(rin(form=tap, read=None, typed_consent=mode)).rule == "form.button"


def test_a_typed_option_sent_before_the_question_is_stale() -> None:
    """Review A-1: a typed "yes" (a label match) sent before the gated question was asked
    (a double send, queued behind the lease) answered an earlier question, not this one."""
    typed = FormMatch(
        kind=FormKind.OPTION, traversal_id=TraversalId(RUN), node_id="q", option_id="yes"
    )
    early = decide(rin(form=typed, read=None, message_at=ASKED - timedelta(seconds=1)))
    assert (early.rule, early.action) == ("form.stale_button", Reask(stale=True))
    on_time = decide(rin(form=typed, read=None))
    assert on_time.action == Deliver(traversal_id=RUN, button="yes")


# --- the conversation's own question is answered by the same request -----------
# The readings below have the shapes the live model returned in evals; before this rule
# each asked the same repeat question again. The question is about an open objective of
# another conversation (a finished one is no longer confirmed).

ELSEWHERE_RUN = uuid4()
ELSEWHERE = objective("balance", run=ELSEWHERE_RUN)
OPEN_REPEATS = {"balance": RepeatMatch(objective=ELSEWHERE)}
AGAIN = "yes, that one"


def open_question(**changes: Any) -> ConversationQuestion:
    fields: dict[str, Any] = {"run": ELSEWHERE_RUN}
    fields.update(changes)
    return asking(AskingKind.REPEAT_OPEN, ELSEWHERE.id, **fields)


def open_idle(reading: Read, **changes: Any) -> RuleInput:
    fields: dict[str, Any] = {
        "read": reading,
        "asking": open_question(),
        "repeats": OPEN_REPEATS,
        "text": AGAIN,
    }
    fields.update(changes)
    return idle(**fields)


REQUEST_ALONE = read(requests=[ask("balance", "now", 1.0)], wants=True)
SAME_REQUEST_READINGS = [
    pytest.param(REQUEST_ALONE, id="request-alone"),
    pytest.param(
        read(
            answer=Answer(
                kind=AnswerKind.CONFIRM,
                value="yes",
                whole_message=False,
                quote="yes",
                confidence=1.0,
            ),
            requests=[ask("balance", "now", 1.0)],
            wants=True,
        ),
        id="partial-yes-and-request",
    ),
    pytest.param(
        read(
            answer=yes(),
            requests=[ask("balance", "now", 1.0, refers_to=ELSEWHERE.id.hex)],
            wants=True,
        ),
        id="whole-yes-and-request-naming-it",
    ),
    pytest.param(
        read(requests=[ask("balance", "now", 0.9, refers_to=ELSEWHERE.id.hex)]),
        id="request-naming-it",
    ),
]


@pytest.mark.parametrize("reading", SAME_REQUEST_READINGS)
def test_the_same_request_agrees_to_the_repeat_question(reading: Read) -> None:
    plan = decide(open_idle(reading))
    assert (plan.rule, plan.action) == (SAME_REQUEST_RULE, Resume(traversal_id=ELSEWHERE_RUN))


def test_while_busy_the_agreed_repeat_follows_the_question_s_now() -> None:
    reading = read(requests=[ask("balance", "now", 1.0)], wants=True)
    now = decide(open_idle(reading, active=active(), asking=open_question(now=True)))
    assert now.action == Resume(traversal_id=ELSEWHERE_RUN)
    later = decide(open_idle(reading, active=active()))
    assert (later.action, later.records) == (
        Reask(noted=True),
        (EnqueueObjective(objective=ELSEWHERE.id),),
    )


def test_a_no_with_the_same_request_declines_the_repeat() -> None:
    reading = read(answer=no(whole=False, quote="no"), requests=[ask("balance", "now", 0.9)])
    plan = decide(open_idle(reading))
    assert (plan.rule, plan.action) == (SAME_REQUEST_RULE, Reask())


@pytest.mark.parametrize(
    ("reading", "rule"),
    [
        pytest.param(
            read(answer=yes(whole=False), requests=[ask("pay", "now")]),
            "request.start",
            id="another-intent",
        ),
        pytest.param(
            read(requests=[ask("balance", "now"), ask("outage", "now")]),
            "request.repeat",
            id="and-another-request",
        ),
        pytest.param(
            read(requests=[ask("balance", "now")], asks=True),
            "request.repeat",
            id="with-a-question",
        ),
        pytest.param(
            read(requests=[ask("balance", "now", refers_to=uuid4().hex)]),
            "request.repeat",
            id="naming-another-objective",
        ),
        pytest.param(read(requests=[ask("balance", "now", 0.5)]), "unclear", id="unsure"),
    ],
)
def test_anything_beside_the_same_request_takes_its_own_row(reading: Read, rule: str) -> None:
    plan = decide(open_idle(reading))
    assert plan.rule == rule


def test_a_detail_the_request_adds_or_a_stale_message_is_not_agreement() -> None:
    detail = read(requests=[ask("pay", "now", details={"ref": "77"})])
    elsewhere = objective("pay", run=uuid4())
    pending = asking(AskingKind.REPEAT_OPEN, elsewhere.id, run=elsewhere.live_run, intent="pay")
    repeats = {"pay": RepeatMatch(objective=elsewhere)}
    plan = decide(idle(read=detail, asking=pending, repeats=repeats, text="pay 77 again"))
    assert plan.rule == "request.repeat"
    stale = decide(open_idle(REQUEST_ALONE, message_at=ASKED - timedelta(1)))
    assert stale.rule != SAME_REQUEST_RULE


def test_next_up_and_repeat_open_answered_by_the_same_request() -> None:
    """The neighbouring loops: "yes, the balance" under "Earlier you also mentioned Balance…"
    and under "You already have Balance in progress…" asked the repeat question again."""
    queued = objective("balance")
    on_agenda = ObjectiveSet(active=None, paused=(), queued=(queued,), recent=())
    open_ = {"balance": RepeatMatch(objective=queued)}
    reading = read(answer=yes(whole=False), requests=[ask("balance", "now")], wants=True)
    for kind in (AskingKind.NEXT_UP, AskingKind.REPEAT_OPEN):
        plan = decide(
            idle(read=reading, asking=asking(kind, queued.id), objectives=on_agenda, repeats=open_)
        )
        assert (plan.rule, plan.action) == (
            SAME_REQUEST_RULE,
            StartObjective(objective=queued.id, intent="balance"),
        )
    # Repeating the active objective whose gated confirmation is pending resumes it;
    # its confirmation is not answered.
    pending = asking(AskingKind.REPEAT_OPEN, PAY.id, run=RUN, now=True, intent="pay")
    again = decide(
        rin(read=read(answer=yes(whole=False), requests=[ask("pay", "now")]), asking=pending)
    )
    assert (again.rule, again.action) == (SAME_REQUEST_RULE, Resume(traversal_id=RUN))


def test_a_no_with_the_same_request_never_ends_a_paused_run() -> None:
    paused_run = uuid4()
    target = uuid4()
    pending = asking(AskingKind.NEXT_UP, target, run=paused_run)
    reading = read(
        answer=no(whole=False, confidence=1.0, quote="no"), requests=[ask("balance", "now")]
    )
    plan = decide(idle(read=reading, asking=pending))
    assert (plan.rule, plan.action) == ("answer.not_whole", Reask())


def test_a_third_ask_in_a_row_is_by_button() -> None:
    detail = read(requests=[ask("balance", "now", details={"x": "1"})], asks=True)
    first = decide(open_idle(detail))
    assert first.rule == "request.repeat"
    third = decide(open_idle(detail, asking=open_question(times_asked=2)))
    assert (third.rule, third.action) == (BY_BUTTON_ASKING_RULE, Reask(by_button=True))
    unclear_answer = read(
        answer=Answer(kind=AnswerKind.VALUE, value="x", whole_message=True, confidence=0.9)
    )
    assert decide(open_idle(unclear_answer)).action == Reask()
    bounded = decide(open_idle(unclear_answer, asking=open_question(times_asked=2)))
    assert (bounded.rule, bounded.action) == (BY_BUTTON_ASKING_RULE, Reask(by_button=True))
    # An answer to it is never held back.
    agreed = decide(open_idle(read(answer=yes()), asking=open_question(times_asked=5)))
    assert agreed.action == Resume(traversal_id=ELSEWHERE_RUN)


GATED_READINGS = [
    read(**answer, **requests, wants=wants_)
    for answer in (
        {},
        {"answer": yes()},
        {"answer": yes(whole=False)},
        {"answer": no(confidence=1.0)},
        {"answer": no(whole=False, quote="no")},
    )
    for requests in (
        {},
        {"requests": [ask("pay", "now", 1.0)]},
        {"requests": [ask("pay", "now", 1.0, refers_to=PAY.id.hex)]},
        {"requests": [ask("balance", "now", 1.0)]},
    )
    for wants_ in (False, True)
]


@pytest.mark.parametrize(
    "pending",
    [
        None,
        *(asking(kind, PAY.id, run=RUN, intent="pay") for kind in AskingKind),
        *(asking(kind, uuid4()) for kind in AskingKind),
        *(asking(kind, PAY.id, run=RUN, intent="pay", times_asked=3) for kind in AskingKind),
    ],
)
@pytest.mark.parametrize("mode", list(TypedConsent))
def test_these_answers_never_make_a_gated_write_easier(
    pending: ConversationQuestion | None, mode: TypedConsent
) -> None:
    """The active run's question is a write-gating CONFIRM. A typed reading reaches it (a
    `Deliver` or `answer.to_verify`) only with no conversation question pending, and only
    a bare whole-message yes/no with nothing else read, as before."""
    for reading in GATED_READINGS:
        plan = decide(rin(read=reading, asking=pending, typed_consent=mode, repeats=OPEN_REPEATS))
        reaches_run = isinstance(plan.action, Deliver) or plan.rule == TO_VERIFY_RULE
        bare = (
            reading.reading.answer is not None
            and reading.reading.answer.whole_message
            and not reading.reading.requests
            and not reading.reading.wants
        )
        assert not reaches_run or (pending is None and bare), (pending, reading, plan)
        if pending is not None:
            assert plan.rule not in {TO_VERIFY_RULE, "answer.verified"}


# --- fixes from live chats -----------------------------------------------------------------


def test_a_wanted_request_no_intent_serves_cannot_help_even_with_missing() -> None:
    """Live chat ("lend me some cash", "book me a hotel in lisbon"): the reading gave `other`,
    `wants` and a `missing` for `other`; one rule sent it to the menu. `wants` and a confident
    request agree it was asked for, so it is a clear request no intent serves."""
    reading = read(
        requests=[ask("other", "now", 0.8)],
        missing=[Missing(for_="other", what="money")],
        wants=True,
    )
    plan = decide(idle(read=reading, text="lend me some cash"))
    assert (plan.rule, plan.action) == ("no_intent", CannotHelp())


def test_cannot_help_is_consistent_for_now_and_after_with_nothing_active() -> None:
    for when in ("now", "after"):
        reading = read(requests=[ask("other", when, 1.0)], wants=True)
        plan = decide(idle(read=reading, text="book me a hotel in lisbon"))
        assert (plan.rule, plan.action) == ("no_intent", CannotHelp())


def test_after_a_menu_cannot_help_takes_the_other_lead() -> None:
    reading = read(requests=[ask("other", "now", 1.0)], wants=True)
    plan = decide(idle(read=reading, text="write a poem for me", menu_turns=1))
    assert (plan.rule, plan.action) == ("no_intent", CannotHelp(again=True))
    third = decide(idle(read=reading, text="write a poem for me", menu_turns=2))
    assert third.action == CannotHelp(again=False)


def test_declining_help_with_nothing_in_progress_closes_without_the_menu() -> None:
    plan = decide(idle(read=read(control=Control.STOP), text="no help needed from you"))
    assert (plan.rule, plan.action) == ("control.close", Close())


def test_stop_with_a_run_still_cancels_it() -> None:
    plan = decide(rin(read=read(control=Control.STOP), active=active(gates_write=False)))
    assert (plan.rule, plan.action) == (
        "control.stop",
        Cancel(traversal_id=RUN, objective=PAY.id, instead=True),
    )


def test_the_unclear_menu_is_never_the_same_reply_twice_in_a_row() -> None:
    first = decide(idle(read=read(), text="and why wouldnt i"))
    second = decide(idle(read=read(), text="hmm", menu_turns=1))
    third = decide(idle(read=read(), text="hmm", menu_turns=2))
    assert (first.rule, first.action) == ("unclear.menu", Menu(lead=MenuLead.UNCLEAR))
    assert second.action == Menu(lead=MenuLead.UNCLEAR_AGAIN)
    assert third.action == Menu(lead=MenuLead.UNCLEAR)


def test_a_person_is_offered_only_where_the_active_graph_allows_it() -> None:
    allowed = active(allows_human_request=True, question=None)
    plan = decide(rin(read=read(), active=allowed, unclear_turns=1, menu_turns=1))
    assert plan.action == Menu(lead=MenuLead.UNCLEAR_AGAIN, person=True)
    not_allowed = decide(
        rin(read=read(), active=active(question=None), unclear_turns=1, menu_turns=1)
    )
    assert not_allowed.action == Menu(lead=MenuLead.UNCLEAR_AGAIN, person=False)


def test_a_question_right_after_a_completed_objective_asks_for_anything_else() -> None:
    done = objective("balance", last=TraversalStatus.COMPLETED)
    objectives = ObjectiveSet(active=None, paused=(), queued=(), recent=(done,))
    plan = decide(idle(read=read(asks=True), objectives=objectives, text="now what"))
    assert (plan.rule, plan.action) == ("unclear.menu", Menu(lead=MenuLead.ANYTHING_ELSE))
    # Once a menu was shown, the next unclear message is led as not understood.
    again = decide(idle(read=read(), objectives=objectives, menu_turns=1))
    assert again.action == Menu(lead=MenuLead.UNCLEAR_AGAIN)
    failed = objective("balance", last=TraversalStatus.FAILED)
    other = ObjectiveSet(active=None, paused=(), queued=(), recent=(failed,))
    assert decide(idle(read=read(asks=True), objectives=other)).action == Menu(
        lead=MenuLead.UNCLEAR
    )


def test_plausible_intents_below_the_route_threshold_are_clarified_not_started() -> None:
    """Live chat ("my gpu hours look far too high"): a complaint that fits two intents is
    read as both below 0.6 (prompt `engine.reading@4`); the rules ask which, never start."""
    reading = read(requests=[ask("balance", "now", 0.55), ask("outage", "now", 0.5)])
    plan = decide(idle(read=reading, text="my hours look far too high"))
    assert (plan.rule, plan.action) == ("unclear", Clarify(intents=("balance", "outage")))


# --- menu emergency button, restated requests, queued objectives ------------


EMERGENCY = "danger"


@pytest.mark.parametrize(
    "changes",
    [{}, {"active": None}, {"human_owner": uuid4()}],
    ids=["objective_active", "nothing_active", "person_owns_chat"],
)
def test_the_emergency_intents_menu_button_starts_the_emergency(changes: dict[str, Any]) -> None:
    """Live chat: the menu shows the emergency graph's own button; its tap was answered
    "that is not something I can do here". It starts the emergency at once, like the emergency
    button, whatever is active and even when a person owns the chat."""
    tap = FormMatch(kind=FormKind.INTENT, argument=EMERGENCY)
    plan = decide(rin(form=tap, read=None, emergency_intents=frozenset({EMERGENCY}), **changes))
    assert (plan.rule, plan.action) == (
        "form.emergency_intent",
        StartEmergency(source="button"),
    )


def test_an_intent_button_the_rules_do_not_offer_is_still_cannot_help() -> None:
    plan = decide(rin(form=FormMatch(kind=FormKind.INTENT, argument="unknown"), read=None))
    assert plan.rule == "no_intent"


RESTATED = "let us do that one now"
COLLECTING = active(question=question("COLLECT", ()), gates_write=False)


def whole_value(text: str = RESTATED) -> Answer:
    return Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=1.0)


@pytest.mark.parametrize(
    "reading",
    [
        read(answer=whole_value(), wants=True, requests=[ask("pay", "now", 1.0)]),
        read(answer=whole_value(), requests=[ask("pay", "now", 1.0, refers_to=PAY.id.hex)]),
        read(answer=whole_value(), wants=True),
    ],
    ids=["request_for_active", "refers_to_active", "wants_only"],
)
def test_a_whole_message_value_that_restates_the_request_is_not_delivered(
    reading: Read,
) -> None:
    """Live chat: under a free-value question the reader copied the message as the value and
    also read it as the active objective's request (or `wants`); the workflow looked the
    sentence up as the value and used up its attempts. It is asked again instead, saying we
    are already on it."""
    plan = decide(rin(read=reading, active=COLLECTING, text=RESTATED))
    assert (plan.rule, plan.action) == (RESTATED_RULE, Reask(on_it=True))


def test_a_whole_message_value_with_nothing_else_is_still_delivered() -> None:
    plan = decide(rin(read=read(answer=whole_value("12345678")), active=COLLECTING))
    assert plan.action == Deliver(traversal_id=RUN, text="12345678")


def test_a_restated_request_under_a_choice_is_a_restated_request() -> None:
    """The rule concerns free values only: under a confirmation the value never fits, and the
    request for the active objective decides: we are on it, the question again."""
    reading = read(answer=whole_value(), requests=[ask("pay", "now", 1.0)])
    plan = decide(rin(read=reading, text=RESTATED))
    assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))


def queued_repeat() -> tuple[Objective, dict[str, Any]]:
    queued = objective("balance")
    return queued, {
        "objectives": ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=()),
        "repeats": {"balance": RepeatMatch(objective=queued)},
    }


def test_now_for_a_queued_objective_starts_it_instead_of_confirming_a_repeat() -> None:
    """Live chat: the queued objective, asked for again "now", was answered "You already
    have it in progress" though it never started. "now" pauses the active one and starts it."""
    queued, changes = queued_repeat()
    plan = decide(rin(read=read(requests=[ask("balance", "now", 1.0)]), **changes))
    assert (plan.rule, plan.action) == (
        "request.now",
        StartObjective(objective=queued.id, intent="balance", now=True),
    )
    assert plan.records == ()


def test_after_or_a_tap_for_a_queued_objective_says_it_is_already_noted() -> None:
    _, changes = queued_repeat()
    after = decide(rin(read=read(requests=[ask("balance", "after", 1.0)]), **changes))
    assert (after.rule, after.action, after.records) == (
        "request.after",
        Reask(already_noted="balance"),
        (),
    )
    tap = decide(
        rin(form=FormMatch(kind=FormKind.INTENT, argument="balance"), read=None, **changes)
    )
    assert (tap.rule, tap.action) == ("form.intent", Reask(already_noted="balance"))


def test_a_queued_objective_asked_for_with_nothing_active_starts() -> None:
    queued, changes = queued_repeat()
    plan = decide(rin(read=read(requests=[ask("balance", "after", 1.0)]), active=None, **changes))
    assert (plan.rule, plan.action) == (
        "request.start",
        StartObjective(objective=queued.id, intent="balance", now=False),
    )


def test_a_paused_objective_with_a_run_is_still_a_repeat_to_confirm() -> None:
    paused = objective("balance", run=uuid4())
    plan = decide(
        rin(
            read=read(requests=[ask("balance", "now", 1.0)]),
            objectives=ObjectiveSet(active=PAY, paused=(paused,), queued=(), recent=()),
            repeats={"balance": RepeatMatch(objective=paused)},
        )
    )
    assert plan.rule == "request.repeat"
    assert isinstance(plan.action, ConfirmRepeat)
    assert plan.action.objective == paused.id


# --- a sentence is not the value of a patterned question (answer.unfit) ----


ANCHORED = r"^\d{9,11}$"
UNANCHORED = r"\d{9,11}"
SENTENCE = "i would like to understand why my node was stopped"


def patterned(pattern: str | None) -> ActiveRun:
    slot = SlotSchema(name="ref", type="string", pattern=pattern)
    asked = question("COLLECT", ()).model_copy(update={"slot": slot})
    return active(question=asked, gates_write=False)


def typed_value(text: str, **changes: Any) -> RuleInput:
    fields: dict[str, Any] = {"read": read(answer=whole_value(text)), "text": text}
    fields.update(changes)
    return rin(**fields)


@pytest.mark.parametrize("pattern", [ANCHORED, UNANCHORED])
def test_a_sentence_nothing_of_which_fits_the_pattern_is_not_delivered(pattern: str) -> None:
    """Live chat: the reader returned the whole sentence as the value of a question whose
    slot declares a pattern; the workflow rejected it and used up one of its attempts."""
    plan = decide(typed_value(SENTENCE, active=patterned(pattern)))
    assert (plan.rule, plan.action) == (UNFIT_RULE, Reask(answer_needed=True))


@pytest.mark.parametrize("pattern", [ANCHORED, UNANCHORED])
@pytest.mark.parametrize(
    "text",
    [
        "1234567890",
        "my number is 1234567890 thanks",
        "123 456 7890",
        "123-456-7890",
        "it is 123 456 7890.",
        "(1234567890)",
        "000000000",
    ],
    ids=["value", "in_sentence", "spaced", "hyphenated", "spaced_in_sentence", "wrapped", "wrong"],
)
def test_a_message_part_of_which_can_fit_the_pattern_is_delivered(pattern: str, text: str) -> None:
    """The workflow's own extractor and validation decide these (a wrong but plausible value
    gets the workflow's own "that is not right" and its attempts)."""
    plan = decide(typed_value(text, active=patterned(pattern)))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=text))


@pytest.mark.parametrize(
    "pattern", [ANCHORED, UNANCHORED, r"^(?:[6-9]\d{9}|[^\s@]+@[^\s@]+\.[^\s@]+)$"]
)
@pytest.mark.parametrize(
    "text",
    [
        "123",
        "12345678234",
        "12 345",
        "2025-2026",
        "a..b@-x",
        "#12/7",
        "\u0967\u0968\u0969",
        "123abc",
        "abc123",
    ],
    ids=[
        "short",
        "long",
        "spaced",
        "ranged",
        "address_like",
        "symbols",
        "other_digits",
        "digits_then_letters",
        "letters_then_digits",
    ],
)
def test_an_attempt_at_the_value_in_the_wrong_form_is_delivered(pattern: str, text: str) -> None:
    """A message with no plain word in it is an attempt at the value, not
    language, so the workflow's own validation answers it (its specific wording, its count
    of attempts) even though nothing of it can fit the pattern."""
    plan = decide(typed_value(text, active=patterned(pattern)))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=text))


@pytest.mark.parametrize(
    "text",
    ["why?", "don't know", "(help)", "\u0928\u0939\u0940\u0902 \u092a\u0924\u093e", "it is 123"],
    ids=["one_word", "apostrophe", "wrapped_word", "other_script", "word_and_short_digits"],
)
def test_a_message_with_a_plain_word_that_cannot_fit_is_still_held_back(text: str) -> None:
    plan = decide(typed_value(text, active=patterned(ANCHORED)))
    assert (plan.rule, plan.action) == (UNFIT_RULE, Reask(answer_needed=True))


@pytest.mark.parametrize(
    "run",
    [patterned(None), patterned(r"(\d"), COLLECTING],
    ids=["no_pattern", "invalid_pattern", "no_slot"],
)
def test_without_a_usable_pattern_the_value_is_delivered(run: ActiveRun) -> None:
    plan = decide(typed_value(SENTENCE, active=run))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=SENTENCE))


def test_the_guard_gives_way_after_the_limit_of_reasks_in_a_row() -> None:
    """Loop safety: after `max_unfit_answers` guard re-asks in a row the message goes to the
    workflow, whose own attempts and handoff take over."""
    run = patterned(ANCHORED)
    once = decide(typed_value(SENTENCE, active=run, unfit_answers=1))
    assert once.rule == UNFIT_RULE
    plan = decide(typed_value(SENTENCE, active=run, unfit_answers=2))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=SENTENCE))
    off = Thresholds(max_unfit_answers=0)
    assert decide(typed_value(SENTENCE, active=run, thresholds=off)).rule == "answer"


def test_a_value_that_is_not_the_whole_message_is_not_guarded() -> None:
    value = "why my node"
    reading = read(
        answer=Answer(kind=AnswerKind.VALUE, value=value, whole_message=False, confidence=1.0)
    )
    plan = decide(rin(read=reading, text=SENTENCE, active=patterned(ANCHORED)))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, text=value))


@pytest.mark.parametrize(
    "node",
    [question(), question("COLLECT", ("a", "b"))],
    ids=["confirm", "choice"],
)
def test_a_patterned_slot_on_a_confirmation_or_choice_changes_nothing(node: NeedInput) -> None:
    slot = SlotSchema(name="ref", type="string", pattern=ANCHORED)
    run = active(question=node.model_copy(update={"slot": slot}))
    plan = decide(typed_value(SENTENCE, active=run))
    assert (plan.rule, plan.action) == ("answer.not_fitting", Reask())


# --- a run waiting for a person nobody picked up yet (phase 1) ---------------------


TEAM_RUN = uuid4()
TEAM = objective("outage", run=TEAM_RUN, status=CaseStatus.WAITING)
HANDED = HandedOff(traversal_id=TEAM_RUN, objective=TEAM)


def queued_team(**changes: Any) -> RuleInput:
    """The objective is with the team and holds the active seat; nothing else runs."""
    fields: dict[str, Any] = {
        "active": None,
        "handed_off": (HANDED,),
        "objectives": ObjectiveSet(active=TEAM, paused=(), queued=(), recent=()),
    }
    fields.update(changes)
    return rin(**fields)


def team_beside_pay(**changes: Any) -> RuleInput:
    """The objective is with the team (paused) while another workflow asks its question."""
    fields: dict[str, Any] = {
        "handed_off": (HANDED,),
        "objectives": ObjectiveSet(active=PAY, paused=(TEAM,), queued=(), recent=()),
    }
    fields.update(changes)
    return rin(**fields)


def posted(rule: str = "handed_off.posted", reply: str = "with_team") -> tuple[str, PostToTeam]:
    return rule, PostToTeam.model_validate(
        {"traversal_id": TEAM_RUN, "objective": TEAM.id, "reply": reply}
    )


def test_phase1_an_unrelated_request_starts_another_workflow() -> None:
    """The stored chat: the handed-off objective does not hold the active seat, so a clear
    request for another intent starts it (not "a member of our team has this conversation")."""
    plan = decide(queued_team(read=read(requests=[ask("balance", "now", 1.0)])))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))
    after = decide(queued_team(read=read(requests=[ask("balance", "after")])))
    assert (after.rule, after.action) == ("request.start", Start(intent="balance"))


@pytest.mark.parametrize(
    "reading",
    [
        read(requests=[ask("outage", "now", refers_to=TEAM.id.hex)]),
        read(requests=[ask("outage", "now", 1.0)]),
        read(requests=[ask("other", refers_to=TEAM.id.hex)], asks=True),
        read(answer=yes()),
        read(),
        read(control=Control.REPEAT),
        read(requests=[ask("other", confidence=0.9)], wants=True),
    ],
    ids=[
        "about_it",
        "its_intent_again",
        "status_question",
        "answer",
        "unclear",
        "repeat",
        "no_intent",
    ],
)
def test_phase1_anything_else_with_nothing_going_on_goes_to_the_task(reading: Read) -> None:
    """About the handed-off topic, its intent asked for again, or anything no other row takes:
    the message goes to the task, and the reply says it is with the team."""
    plan = decide(queued_team(read=reading))
    assert (plan.rule, plan.action) == posted()


def test_phase1_a_request_for_another_intent_naming_it_is_a_new_request() -> None:
    """Another catalog intent about the objective with the team starts on its own."""
    reading = read(requests=[ask("balance", "now", refers_to=TEAM.id.hex)])
    plan = decide(queued_team(read=reading))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))


def test_phase1_the_request_about_it_is_dropped_beside_another_request() -> None:
    """Asking about it and for something else at once: the other request takes its row; the
    request about it never starts a second objective of its intent."""
    reading = read(requests=[ask("outage", "now", 1.0), ask("balance", "now", 1.0)])
    plan = decide(queued_team(read=reading))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))
    assert plan.records == ()


def test_phase1_another_workflow_running_takes_its_answers_and_requests() -> None:
    """The workflow started meanwhile is the active one: its question is answered as usual,
    a "now" request pauses it as usual; only a message about the objective with the team
    goes to the task."""
    answer = decide(team_beside_pay(read=read(answer=yes())))
    assert (answer.rule, answer.action) == (TO_VERIFY_RULE, Deliver(traversal_id=RUN, button="yes"))
    now = decide(team_beside_pay(read=read(requests=[ask("balance", "now", 1.0)])))
    assert (now.rule, now.action) == ("request.now", PauseAndStart(intent="balance"))
    about = decide(team_beside_pay(read=read(requests=[ask("outage", refers_to=TEAM.id.hex)])))
    assert (about.rule, about.action) == posted()


def test_phase1_a_request_for_a_person_goes_to_the_task_already_queued() -> None:
    """Already with the team: no second handoff, even through a workflow that allows one."""
    plan = decide(queued_team(read=read(control=Control.HUMAN)))
    assert (plan.rule, plan.action) == posted("handed_off.person", "person")
    beside = team_beside_pay(
        read=read(control=Control.HUMAN), active=active(allows_human_request=True)
    )
    assert (decide(beside).rule, decide(beside).action) == posted("handed_off.person", "person")


def test_phase1_stop_never_cancels_the_run_waiting_for_a_person() -> None:
    """With nothing else going on, `stop` is about the objective with the team: its run waits
    for a person and is not cancelled from the chat; the message goes to the task. With
    another workflow running, `stop` stops that one, as before."""
    plan = decide(queued_team(read=read(control=Control.STOP)))
    assert (plan.rule, plan.action) == posted("handed_off.stop", "stop")
    other = decide(team_beside_pay(read=read(control=Control.STOP)))
    assert (other.rule, other.action) == (
        "control.stop",
        Cancel(traversal_id=RUN, objective=PAY.id, instead=True),
    )


def test_phase1_help_shows_the_menu() -> None:
    assert decide(queued_team(read=read(control=Control.HELP))).rule == "control.help"


def test_phase1_danger_comes_first() -> None:
    """Hazard and the emergency button beat the objective with the team."""
    assert decide(queued_team(read=read(hazard=True))).rule == "hazard.model"
    down = Unread(attempts=())
    assert decide(queued_team(read=down, screen_hit=True)).rule == "hazard.screen"
    tap = decide(queued_team(form=FormMatch(kind=FormKind.HAZARD), read=None))
    assert tap.rule == "form.hazard_button"


def test_phase1_no_model_with_nothing_going_on_goes_to_the_task() -> None:
    assert (decide(queued_team(read=Unread(attempts=()))).rule) == "handed_off.posted"
    busy = decide(team_beside_pay(read=Unread(attempts=())))
    assert (busy.rule, busy.action) == ("model_down", Reask(emergency=True))


def test_phase1_taps() -> None:
    """Another intent's button takes the ordinary rows; its own intent or topic goes to the
    task; with nothing else going on any other tap does too; the running workflow's own
    button is delivered as usual."""
    other = decide(queued_team(form=FormMatch(kind=FormKind.INTENT, argument="balance"), read=None))
    assert (other.rule, other.action) == ("form.intent", Start(intent="balance"))
    own = FormMatch(kind=FormKind.INTENT, argument="outage")
    assert (decide(queued_team(form=own, read=None)).rule) == "handed_off.form"
    assert (decide(team_beside_pay(form=own, read=None)).rule) == "handed_off.form"
    topic = FormMatch(kind=FormKind.TOPIC, argument=TEAM.id.hex)
    assert decide(team_beside_pay(form=topic, read=None)).action == posted()[1]
    old = FormMatch(kind=FormKind.BUTTON, traversal_id=TraversalId(TEAM_RUN), node_id="q")
    assert (decide(queued_team(form=old, read=None)).rule) == "handed_off.form"
    button = FormMatch(
        kind=FormKind.BUTTON, traversal_id=TraversalId(RUN), node_id="q", option_id="no"
    )
    plan = decide(team_beside_pay(form=button, read=None))
    assert (plan.rule, plan.action) == ("form.button", Deliver(traversal_id=RUN, button="no"))


def test_phase2_the_person_owns_the_whole_chat() -> None:
    """Picked up (or asked for): every message but danger goes to the person, as before."""
    owner = TEAM_RUN
    plan = decide(queued_team(read=read(requests=[ask("balance", "now", 1.0)]), human_owner=owner))
    assert (plan.rule, plan.action) == ("owner_agent", PostToAgent(traversal_id=owner))
    tap = FormMatch(kind=FormKind.INTENT, argument="balance")
    assert decide(queued_team(form=tap, read=None, human_owner=owner)).rule == "form.owner_agent"
    assert decide(queued_team(read=read(hazard=True), human_owner=owner)).rule == "hazard.model"


def _view(status: TraversalStatus, task: HandoffTask | None) -> OpenTraversal:
    return OpenTraversal(
        traversal_id=TraversalId(TEAM_RUN),
        graph="outage@1",
        graph_id="outage",
        title="Outage",
        status=status,
        created_at=NOW,
        updated_at=NOW,
        task=task,
    )


def test_which_phase_a_run_waiting_for_a_person_is_in() -> None:
    """Phase 2 when the task was picked up, when the customer asked for the person (recorded
    here, or in the conversation the task came from), or with no task (as before); else
    phase 1. A run not waiting for a person is neither."""
    task = HandoffTask(task_id=uuid4(), claimed=False)
    waiting = TraversalStatus.WAITING_HUMAN
    assert with_team(_view(waiting, task))
    assert not with_person(_view(waiting, task))
    assert with_person(_view(waiting, replace(task, claimed=True)))
    assert with_person(_view(waiting, task), requested=(task.task_id,))
    assert with_person(_view(waiting, replace(task, person_requested=True)))
    assert with_person(_view(waiting, None))
    running = _view(TraversalStatus.AWAITING_INPUT, None)
    assert not with_person(running)
    assert not with_team(running)


# --- greetings and no cold exit -----------------------------------------

SWITCHED = Thresholds()


def test_greeting_alone_with_nothing_pending_is_the_welcome_menu() -> None:
    plan = decide(idle(read=read(greets=True), thresholds=SWITCHED))
    assert (plan.rule, plan.action) == ("greeting.menu", Menu(lead=MenuLead.GREETING))


def test_a_greeting_right_after_a_menu_takes_another_lead() -> None:
    plan = decide(idle(read=read(greets=True), thresholds=SWITCHED, menu_turns=1))
    assert plan.action == Menu(lead=MenuLead.AGAIN)


def test_greeting_alone_mid_workflow_asks_the_question_again() -> None:
    plan = decide(rin(read=read(greets=True), thresholds=SWITCHED, unclear_turns=1))
    assert (plan.rule, plan.action) == ("greeting.reask", Reask(greeted=True))


def test_greeting_with_a_request_is_the_request() -> None:
    reading = read(greets=True, requests=[ask("balance")], wants=True)
    plan = decide(idle(read=reading, thresholds=SWITCHED))
    assert (plan.rule, plan.action) == ("request.start", Start(intent="balance"))


def test_greeting_with_an_unsure_request_is_still_unclear() -> None:
    reading = read(greets=True, requests=[ask("balance", confidence=0.5)])
    plan = decide(idle(read=reading, thresholds=SWITCHED))
    assert plan.rule.startswith("unclear")


def test_stop_with_a_want_stops_then_starts_it() -> None:
    reading = read(control=Control.STOP, requests=[ask("balance")], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=SWITCHED))
    assert plan.rule == "control.stop_start"
    assert plan.action == Cancel(traversal_id=RUN, objective=PAY.id, then=Start(intent="balance"))


def test_later_wants_are_queued_after_the_started_one() -> None:
    reading = read(control=Control.STOP, requests=[ask("balance"), ask("outage")], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=SWITCHED))
    assert plan.records == (RecordObjective(intent="outage", details={}, background=True),)


def test_stop_alone_asks_what_to_do_instead() -> None:
    plan = decide(rin(read=read(control=Control.STOP), thresholds=SWITCHED))
    assert (plan.rule, plan.action) == (
        "control.stop",
        Cancel(traversal_id=RUN, objective=PAY.id, instead=True),
    )


def test_a_want_for_the_stopped_intent_is_a_stop_alone() -> None:
    reading = read(control=Control.STOP, requests=[ask("pay")], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=SWITCHED))
    assert plan.action == Cancel(traversal_id=RUN, objective=PAY.id, instead=True)


def test_a_stop_with_a_want_never_declines_a_gated_write() -> None:
    reading = read(control=Control.STOP, requests=[ask("balance")], wants=True)
    plan = decide(rin(read=reading, thresholds=SWITCHED))
    assert (plan.rule, plan.action) == ("control.not_whole", Reask())


# --- buttons are messages ---------------------------------------------

PRESS = FormMatch(kind=FormKind.BUTTON, traversal_id=TraversalId(RUN), node_id="q", option_id="yes")


def test_a_label_asking_for_another_intent_ends_the_run_and_starts_it() -> None:
    label = read(answer=yes(), requests=[ask("balance", refers_to="x")], wants=True)
    plan = decide(rin(form=PRESS, read=None, label_read=label))
    assert plan.rule == "form.label_start"
    assert plan.action == Cancel(
        traversal_id=RUN, objective=PAY.id, then=Start(intent="balance"), quiet=True
    )


def test_a_label_read_as_the_background_request_is_the_answer() -> None:
    """The background request is already going on; a pressed option of the
    front run read as asking for it is still the press's own answer."""
    lane = objective("balance", run=uuid4())
    objectives = ObjectiveSet(active=PAY, background=lane, paused=(), queued=(), recent=())
    label = read(answer=yes(), requests=[ask("balance")], wants=True)
    plan = decide(rin(form=PRESS, read=None, label_read=label, objectives=objectives))
    assert (plan.rule, plan.action) == ("form.button", Deliver(traversal_id=RUN, button="yes"))


def test_a_label_that_is_only_an_answer_is_delivered() -> None:
    plan = decide(rin(form=PRESS, read=None, label_read=read(answer=yes())))
    assert (plan.rule, plan.action) == ("form.button", Deliver(traversal_id=RUN, button="yes"))


def test_a_label_asking_for_the_running_intent_or_unsure_is_delivered() -> None:
    for request in (ask("pay"), ask("balance", confidence=0.5)):
        plan = decide(rin(form=PRESS, read=None, label_read=read(requests=[request])))
        assert plan.rule == "form.button"


def test_a_label_asking_for_a_person_goes_the_typed_way() -> None:
    label = read(control=Control.HUMAN)
    plan = decide(rin(form=PRESS, read=None, label_read=label))
    assert (plan.rule, plan.action) == ("form.label_human_unavailable", PersonUnavailable())
    run = active(allows_human_request=True)
    plan = decide(rin(form=PRESS, read=None, label_read=label, active=run))
    assert plan.action == PassHumanRequest(traversal_id=RUN)
    voice = rin(
        form=PRESS, read=None, label_read=label, active=run, voice_handoff_graph_id="voice_support"
    )
    assert decide(voice).action == StartVoiceHandoff()


# --- a refusal of the run's purpose with a want ---------------------

REFUSING = Thresholds()


def test_refusing_the_run_and_asking_for_another_stops_and_starts_it() -> None:
    reading = read(requests=[ask("balance", "instead")], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=REFUSING))
    assert plan.rule == "control.stop_start"
    assert plan.action == Cancel(traversal_id=RUN, objective=PAY.id, then=Start(intent="balance"))


def test_an_unsure_request_instead_is_never_a_bare_stop() -> None:
    reading = read(requests=[ask("balance", "instead", confidence=0.5)], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=REFUSING))
    assert not isinstance(plan.action, Cancel)


def test_never_at_a_gated_write() -> None:
    reading = read(requests=[ask("balance", "instead")], wants=True)
    gated = decide(rin(read=reading, active=active(gates_write=True), thresholds=REFUSING))
    assert gated.rule != "control.stop_start"


def test_an_instead_request_naming_the_refused_objective_is_a_fresh_request() -> None:
    reading = read(requests=[ask("balance", "instead", refers_to=PAY.id.hex)], wants=True)
    plan = decide(rin(read=reading, active=active(gates_write=False), thresholds=REFUSING))
    assert plan.rule == "control.stop_start"
    assert plan.action == Cancel(traversal_id=RUN, objective=PAY.id, then=Start(intent="balance"))
    gated = decide(rin(read=reading, active=active(gates_write=True), thresholds=REFUSING))
    assert gated.action == PauseAndStart(intent="balance")


# --- going back ----------------------------------------------

BACKING = Thresholds()


def test_back_moves_the_asking_run_back_and_never_cancels() -> None:
    plan = decide(rin(read=read(control=Control.BACK), thresholds=BACKING))
    assert (plan.rule, plan.action) == ("control.back", Back(traversal_id=RUN))


def test_back_with_no_run_asking_shows_the_menu() -> None:
    plan = decide(idle(read=read(control=Control.BACK), thresholds=BACKING))
    assert (plan.rule, plan.action) == ("control.back_menu", Menu())
    waiting = decide(
        rin(read=read(control=Control.BACK), active=active(question=None), thresholds=BACKING)
    )
    assert waiting.rule == "control.back_menu"


# --- a quoted option beside a request with no details ------------------------

MENU = active(question=question("CHOOSE", ("email_copy", "pdf")), gates_write=False)
QUOTED = Answer(
    kind=AnswerKind.CHOICE,
    value="email_copy",
    whole_message=False,
    quote="email copies",
    confidence=1.0,
)
BESIDE = "go with email copies, set that up"


def test_a_quoted_option_beside_a_bare_request_is_delivered_and_the_request_queued() -> None:
    reading = read(answer=QUOTED, requests=[ask("balance")], wants=True)
    plan = decide(rin(read=reading, active=MENU, text=BESIDE, thresholds=Thresholds()))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, button="email_copy"))
    assert plan.records


@pytest.mark.parametrize(
    ("answer", "requests", "on"),
    [
        (QUOTED, [ask("balance", details={"ref": "9"})], True),
        (QUOTED.model_copy(update={"value": "other"}), [ask("balance")], True),
        (QUOTED.model_copy(update={"quote": "paper"}), [ask("balance")], True),
    ],
)
def test_is_not_taken_off_with_details_unlisted_or_unquoted(
    answer: Answer, requests: list[Request], on: bool
) -> None:
    reading = read(answer=answer, requests=requests, wants=True)
    plan = decide(rin(read=reading, active=MENU, text=BESIDE, thresholds=Thresholds()))
    assert not isinstance(plan.action, Deliver)


# --- an intent id no catalog lists is unclear, not "we cannot help" ------------


@pytest.mark.parametrize("wants", [True, False])
def test_f1_a_confident_request_for_an_unlisted_intent_is_unclear_not_cannot_help(
    wants: bool,
) -> None:
    reading = read(requests=[ask("VIEW_VIEW_INVOICE", "now", 1.0)], wants=wants)
    plan = decide(idle(read=reading, text="i want to see the invoice for my new cluster"))
    assert plan.rule.startswith("unclear")
    assert not isinstance(plan.action, CannotHelp)
    busy = decide(rin(read=reading, text="i want to see the invoice for my new cluster"))
    assert busy.rule.startswith("unclear")


def test_f1_explicit_other_still_cannot_help() -> None:
    reading = read(requests=[ask("other", "now", 1.0)], wants=True)
    plan = decide(idle(read=reading, text="write a poem for me"))
    assert (plan.rule, plan.action) == ("no_intent", CannotHelp())


def test_f1_other_beside_an_unlisted_intent_is_still_cannot_help() -> None:
    reading = read(requests=[ask("NOPE", "now", 1.0), ask("other", "now", 1.0)], wants=True)
    assert decide(idle(read=reading, text="write a poem")).rule == "no_intent"


# --- "later" only when the message says so ---------------------------------------

ASKING = active(question=question("CHOICE", ("card", "upi")), gates_write=False)


@pytest.mark.parametrize(
    ("when_quote", "text"),
    [
        (None, "i want to check my balance"),
        ("as well", "i want to check my balance"),  # a quote that is not in the message
        ("i want to check my balance", "i want to check my balance"),  # the whole message
    ],
    ids=["no-quote", "quote-not-said", "whole-message"],
)
def test_f5_after_without_its_words_in_the_message_is_now(
    when_quote: str | None, text: str
) -> None:
    reading = read(requests=[ask("balance", "after", 0.9, when_quote=when_quote)])
    plan = decide(rin(read=reading, active=ASKING, text=text))
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))


def test_f5_an_omitted_when_is_now() -> None:
    reading = read(requests=[Request(intent="balance", confidence=0.9)])
    plan = decide(rin(read=reading, active=ASKING, text="balance please"))
    assert plan.action == PauseAndStart(intent="balance")


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("after this I also want my balance", "after this I also"),
        ("এরপর ব্যালান্সটাও দেখতে চাই", "এরপর"),
        ("इसके बाद बैलेंस भी देखना है", "इसके बाद"),
    ],
    ids=["en", "bn", "hi"],
)
def test_f5_after_with_its_words_quoted_is_queued(text: str, quote: str) -> None:
    reading = read(requests=[ask("balance", "after", 0.9, when_quote=quote)])
    plan = decide(rin(read=reading, active=ASKING, text=text))
    assert (plan.rule, plan.action) == ("request.after", Reask(noted=True))
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_f5_a_paused_objective_asked_for_without_later_words_resumes() -> None:
    paused_run = uuid4()
    paused = objective("balance", run=paused_run)
    objectives = ObjectiveSet(active=PAY, paused=(paused,), queued=(), recent=())
    reading = read(
        requests=[ask("balance", "after", 0.9, when_quote=None, refers_to=paused.id.hex)]
    )
    plan = decide(rin(read=reading, active=ASKING, objectives=objectives, text="my balance"))
    assert plan.action == Resume(traversal_id=paused_run)


def test_f5_a_queued_objective_asked_for_without_later_words_starts_now() -> None:
    queued = objective("balance")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    reading = read(requests=[ask("balance", "after", 0.9, when_quote=None)])
    plan = decide(
        rin(
            read=reading,
            active=ASKING,
            objectives=objectives,
            text="my balance",
            repeats={"balance": RepeatMatch(objective=queued)},
        )
    )
    assert plan.action == StartObjective(objective=queued.id, intent="balance", now=True)


def test_f5_instead_without_the_refusal_quoted_pauses_and_never_ends() -> None:
    """ "Instead" ends the active objective only with the customer's words;
    otherwise it is "now": the active one is paused and offered again afterwards."""
    reading = read(requests=[ask("balance", "instead", 0.9, when_quote=None)])
    plan = decide(rin(read=reading, active=ASKING, text="show my balance"))
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))
    quoted = read(requests=[ask("balance", "instead", 0.9, when_quote="dont want to pay")])
    stop = decide(rin(read=quoted, active=ASKING, text="dont want to pay, show my balance"))
    assert stop.rule == "control.stop_start"
    assert isinstance(stop.action, Cancel)


def test_f5_a_tap_still_queues_with_an_objective_active() -> None:
    tap = FormMatch(kind=FormKind.INTENT, argument="balance")
    plan = decide(rin(form=tap, read=None, active=ASKING))
    assert (plan.rule, plan.action) == ("form.intent", Reask(noted=True))


# --- the active objective's intent asked again for another thing -------------

CHOOSING = active(question=question("CHOICE", ("card", "upi")), gates_write=False)
OTHER_ACCOUNT = "pay for my other account"


def apart(when: str = "now", quote: str = "other account", **kw: Any) -> Request:
    return ask("pay", when, 0.9, another=Another(objective=PAY.id.hex, quote=quote), **kw)


def test_another_thing_at_a_question_replaces_the_run() -> None:
    plan = decide(rin(read=read(requests=[apart()]), active=CHOOSING, text=OTHER_ACCOUNT))
    assert (plan.rule, plan.action) == (
        "request.another",
        Replace(traversal_id=RUN, objective=PAY.id, start=Start(intent="pay")),
    )


def test_refers_to_naming_the_objective_is_cleared_and_still_replaces() -> None:
    request = apart(refers_to=PAY.id.hex)
    plan = decide(rin(read=read(requests=[request]), active=CHOOSING, text=OTHER_ACCOUNT))
    assert isinstance(plan.action, Replace)


@pytest.mark.parametrize(
    "changes",
    [
        {"another": Another(objective=PAY.id.hex, quote="another card")},  # quote not said
        {"another": Another(objective=uuid4().hex, quote="other account")},  # not listed
        {"confidence": 0.6},  # below the route floor
    ],
    ids=["unquoted", "unlisted", "unsure"],
)
def test_an_unverified_another_is_the_request_restated(changes: dict[str, Any]) -> None:
    request = apart().model_copy(update=changes)
    plan = decide(rin(read=read(requests=[request]), active=CHOOSING, text=OTHER_ACCOUNT))
    assert not isinstance(plan.action, Replace)
    if "confidence" not in changes:
        assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))


def test_another_objective_of_a_different_intent_is_not_replaced() -> None:
    balance = objective("balance", run=uuid4())
    objectives = ObjectiveSet(active=PAY, paused=(balance,), queued=(), recent=())
    request = ask("pay", "now", 0.9, another=Another(objective=balance.id.hex, quote="other"))
    plan = decide(
        rin(read=read(requests=[request]), active=CHOOSING, objectives=objectives, text="other")
    )
    assert not isinstance(plan.action, Replace)


def test_never_at_a_confirmation_that_gates_a_write() -> None:
    plan = decide(rin(read=read(requests=[apart()]), text=OTHER_ACCOUNT))
    assert (plan.rule, plan.action) == (RESTATED_REQUEST_RULE, Reask(on_it=True))


def test_at_a_wait_pauses_and_starts_never_cancels() -> None:
    waiting = active(question=None, gates_write=False)
    plan = decide(rin(read=read(requests=[apart()]), active=waiting, text=OTHER_ACCOUNT))
    assert (plan.rule, plan.action) == ("request.another", PauseAndStart(intent="pay"))


def test_after_queues_a_new_objective_of_the_same_intent() -> None:
    request = apart("after", when_quote="after this")
    plan = decide(
        rin(read=read(requests=[request]), active=CHOOSING, text=f"{OTHER_ACCOUNT}, after this")
    )
    assert (plan.rule, plan.action) == ("request.after", Reask(noted=True))
    assert plan.records == (RecordObjective(intent="pay", background=True),)


def test_not_while_the_conversations_own_question_is_pending() -> None:
    asking = ConversationQuestion(
        kind=AskingKind.REPEAT_OPEN,
        objective=PAY.id,
        intent="pay",
        title="pay",
        asked_at=ASKED,
    )
    plan = decide(
        rin(read=read(requests=[apart()]), active=CHOOSING, asking=asking, text=OTHER_ACCOUNT)
    )
    assert not isinstance(plan.action, Replace)


def test_a_request_for_another_thing_is_never_a_repeat_of_a_paused_one() -> None:
    paused_run = uuid4()
    paused = objective("pay", run=paused_run)
    balance = objective("balance", run=RUN)
    objectives = ObjectiveSet(active=balance, paused=(paused,), queued=(), recent=())
    request = ask("pay", "now", 0.9, another=Another(objective=paused.id.hex, quote="other"))
    plan = decide(
        rin(
            read=read(requests=[request]),
            active=active(objective=balance, question=question("CHOICE", ("a", "b"))),
            objectives=objectives,
            repeats={"pay": RepeatMatch(objective=paused)},
            text="the other one",
        )
    )
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="pay"))


def test_the_objective_with_the_team_is_not_posted_a_request_for_another_thing() -> None:
    handed = HandedOff(traversal_id=uuid4(), objective=PAY)
    request = ask("pay", "now", 0.9, another=Another(objective=PAY.id.hex, quote="other"))
    plan = decide(
        idle(
            read=read(requests=[request]),
            handed_off=(handed,),
            objectives=ObjectiveSet(active=None, paused=(PAY,), queued=(), recent=()),
            text="the other one",
        )
    )
    assert not isinstance(plan.action, PostToTeam)


# --- ruling out options leaves one: that is the answer ---------------------

PLACES = active(
    question=question("CHOOSE", ("PAY_IN_CONSOLE", "BOOK_CALL", "WIRE_TRANSFER")),
    gates_write=False,
)
BY_ELIMINATION = Deliver(traversal_id=RUN, button="PAY_IN_CONSOLE", to_check=True)
"""An option left by ruling out the rest names no option: checked first."""
NO_VISIT = "id rather not join a support call"


def ruled_out(
    value: str = "PAY_IN_CONSOLE",
    excludes: tuple[str, ...] = ("BOOK_CALL", "WIRE_TRANSFER"),
    quote: str = NO_VISIT,
    confidence: float = 1.0,
) -> Answer:
    return Answer(
        kind=AnswerKind.CHOICE,
        value=value,
        whole_message=True,
        quote=quote,
        excludes=list(excludes),
        confidence=confidence,
    )


def test_one_option_left_is_the_answer_not_a_refusal() -> None:
    """The reading held the answer beside a request marked "instead"; a rule once stopped the
    run. Ruling out two of three options leaves the answer."""
    refusal = ask("balance", "instead", 1.0, when_quote=NO_VISIT)
    plan = decide(
        rin(read=read(answer=ruled_out(), requests=[refusal]), active=PLACES, text=NO_VISIT)
    )
    assert (plan.rule, plan.action) == ("answer", BY_ELIMINATION)
    assert plan.records == ()


def test_one_option_left_beats_a_stop() -> None:
    reading = read(answer=ruled_out(), control=Control.STOP)
    plan = decide(rin(read=reading, active=PLACES, text=NO_VISIT))
    assert (plan.rule, plan.action) == ("answer", BY_ELIMINATION)


def test_a_request_not_marked_instead_is_still_queued() -> None:
    reading = read(answer=ruled_out(), requests=[ask("balance", "now", 0.9)])
    plan = decide(rin(read=reading, active=PLACES, text=f"{NO_VISIT}, and my balance"))
    assert plan.rule == "answer"
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_more_than_one_left_asks_again_and_never_stops() -> None:
    refusal = ask("balance", "instead", 1.0, when_quote="id rather not pay by wire")
    answer = ruled_out(excludes=("WIRE_TRANSFER",), quote="id rather not pay by wire")
    for reading in (
        read(answer=answer, requests=[refusal]),
        read(answer=answer, control=Control.STOP),
    ):
        plan = decide(rin(read=reading, active=PLACES, text="id rather not pay by wire"))
        assert (plan.rule, plan.action) == ("answer.not_one_left", Reask())


@pytest.mark.parametrize(
    "answer",
    [
        ruled_out(excludes=("BOOK_CALL", "NOPE")),  # an exclude that is not offered
        ruled_out(quote="i never said this"),  # the quote is not in the message
        ruled_out(value="BOOK_CALL"),  # the value is ruled out itself
        ruled_out(confidence=0.5),  # unsure
    ],
    ids=["unoffered", "unquoted", "value-excluded", "unsure"],
)
def test_an_unchecked_elimination_is_not_taken(answer: Answer) -> None:
    """Ruling out does not take it, so the quoted refusal beside it decides."""
    refusal = ask("balance", "instead", 1.0, when_quote=NO_VISIT)
    text = f"{NO_VISIT}, show my balance"
    plan = decide(rin(read=read(answer=answer, requests=[refusal]), active=PLACES, text=text))
    assert plan.rule == "control.stop_start"


def test_never_at_a_confirmation_or_a_gated_write() -> None:
    confirm = ruled_out(value="yes", excludes=("no",), quote=NO_VISIT)
    plan = decide(rin(read=read(answer=confirm), text=NO_VISIT))  # the default gates a write
    assert plan.rule != "answer"
    gated = replace(PLACES, gates_write=True)
    many = ruled_out(excludes=("WIRE_TRANSFER",))
    plan = decide(rin(read=read(answer=many), active=gated, text=NO_VISIT))
    assert plan.rule != "answer.not_one_left"


def test_a_request_for_a_person_keeps_its_row() -> None:
    reading = read(answer=ruled_out(), control=Control.HUMAN)
    plan = decide(
        rin(read=reading, active=replace(PLACES, allows_human_request=True), text=NO_VISIT)
    )
    assert isinstance(plan.action, PassHumanRequest)


def test_without_excludes_the_rows_are_unchanged() -> None:
    """The run still stops and starts for a quoted refusal with no options ruled out."""
    refusal = ask("balance", "instead", 1.0, when_quote="dont want to pay")
    plan = decide(
        rin(read=read(requests=[refusal]), active=PLACES, text="dont want to pay, show balance")
    )
    assert plan.rule == "control.stop_start"


def test_a_part_ruling_out_beside_a_request_wanted_now_is_a_switch() -> None:
    """ "call lagbe na, shudhu balance ta bolo" read as ruling out the call
    options (a part of the message) and a request wanted now for another intent: the switch
    is what the message asks; the run is paused, never answered for the customer."""
    part = ruled_out(quote="no call for me")
    part = part.model_copy(update={"whole_message": False})
    text = "no call for me, show my balance"
    reading = read(answer=part, requests=[ask("balance", "now", 0.9)])
    plan = decide(rin(read=reading, active=PLACES, text=text))
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))


def test_a_part_ruling_out_beside_a_request_for_later_is_still_the_answer() -> None:
    part = ruled_out(quote="no call for me")
    part = part.model_copy(update={"whole_message": False})
    text = f"no call for me, {TIMING} my balance"
    reading = read(answer=part, requests=[ask("balance", "after", 0.9)])
    plan = decide(rin(read=reading, active=PLACES, text=text))
    assert (plan.rule, plan.action) == ("answer", BY_ELIMINATION)
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_a_whole_message_ruling_out_keeps_the_answer_beside_a_request() -> None:
    """The model often adds the request the remaining option leads to; ruling out is all the
    message says, so the answer stands."""
    reading = read(answer=ruled_out(), requests=[ask("balance", "now", 0.9)])
    plan = decide(rin(read=reading, active=PLACES, text=NO_VISIT))
    assert (plan.rule, plan.action) == ("answer", BY_ELIMINATION)


def test_f5_instead_quoting_the_whole_message_is_now() -> None:
    """The refusal words must be a part of the message: the whole message both asks and
    refuses, so it is read as now (pause, offer to go back), never an end."""
    text = "hold on, I have to pay first, it's urgent"
    reading = read(requests=[ask("balance", "instead", 0.9, when_quote=text)])
    plan = decide(rin(read=reading, active=ASKING, text=text))
    assert (plan.rule, plan.action) == ("request.now", PauseAndStart(intent="balance"))


def test_a_choice_quoting_the_requests_timing_words_is_not_taken() -> None:
    """`also_is_queued_mixed_language` under reading@9: the invented option quoted the
    request's own `when_quote`; one phrase is not both."""
    invented = Answer(
        kind=AnswerKind.CHOICE, value="upi", whole_message=False, confidence=0.9, quote="iske baad"
    )
    reading = read(answer=invented, requests=[ask("balance", "after", 0.9, when_quote="iske baad")])
    plan = decide(rin(read=reading, active=METHODS, text=ALSO))
    assert (plan.rule, plan.action) == ("request.after", Reask(noted=True))


# --- a run question with exactly yes/no options takes a typed yes or no ----------


def test_a_confirmation_answers_a_choose_question_whose_options_are_yes_and_no() -> None:
    """The engine's keep-or-change offer is a CHOOSE with options yes/no: a typed yes in any
    language is read as a confirmation and delivered as the option of the same id."""
    offer = active(question=question("CHOOSE", ("yes", "no")), gates_write=False)
    plan = decide(rin(read=read(answer=yes()), active=offer, text="haan"))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, button="yes"))


def test_a_value_of_the_questions_own_form_answers_the_keep_or_change_offer() -> None:
    """The offer carries the slot of the question behind it; a value that could fit
    its pattern is delivered as typed, other words are not an answer."""
    slot = SlotSchema(name="ref", type="string", pattern=r"^[0-9]{8}$")
    asked = question("COLLECT", ("yes", "no")).model_copy(update={"slot": slot})
    offer = active(question=asked, gates_write=False)

    def typed(text: str) -> Plan:
        value = Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=1.0)
        return decide(rin(read=read(answer=value), active=offer, text=text))

    assert typed("22000002").action == Deliver(traversal_id=RUN, text="22000002")
    assert typed("the other one").rule == "answer.not_fitting"
    parted = SlotSchema(name="ref", type="string", pattern=r"^[0-9]{2}/[0-9]{5}/[0-9]{2}$")
    offer = active(
        question=question("COLLECT", ("yes", "no")).model_copy(update={"slot": parted}),
        gates_write=False,
    )
    assert typed("12 / 34567 / 89").action == Deliver(traversal_id=RUN, text="12 / 34567 / 89")
    assert typed("12-34567-89").rule == "answer.not_fitting"
    spaced = SlotSchema(name="ref", type="string", pattern=r"^[0-9]{4} [0-9]{4}$")
    offer = active(
        question=question("COLLECT", ("yes", "no")).model_copy(update={"slot": spaced}),
        gates_write=False,
    )
    assert typed("1234 5678").action == Deliver(traversal_id=RUN, text="1234 5678")
    plain = active(question=question("CHOOSE", ("yes", "no")), gates_write=False)
    value = Answer(kind=AnswerKind.VALUE, value="22000002", whole_message=True, confidence=1.0)
    unslotted = decide(rin(read=read(answer=value), active=plain, text="22000002"))
    assert unslotted.rule == "answer.not_fitting"


def test_a_confirmation_does_not_answer_other_choose_options() -> None:
    menu = active(question=question("CHOOSE", ("yes", "no", "later")), gates_write=False)
    plan = decide(rin(read=read(answer=yes()), active=menu, text="haan"))
    assert plan.rule == "answer.not_fitting"


# --- unchecked quotes -------------------------------------------------------------------


@pytest.mark.parametrize(
    "another",
    [
        Another(objective=TEAM.id.hex, quote="never said"),  # the quote is not in the message
        Another(objective=uuid4().hex, quote="update"),  # no such objective
    ],
    ids=["unquoted", "unlisted"],
)
def test_an_unchecked_another_never_pulls_a_request_from_the_team(
    another: Another,
) -> None:
    """`_team_for` read `another` before `_apart` checked it, so an unchecked one
    made a request about the objective with the team a new request (a second outage run)."""
    request = ask("outage", "now", 1.0, another=another)
    plan = decide(queued_team(read=read(requests=[request]), text="any update on the outage"))
    assert (plan.rule, plan.action) == posted()


def test_a_checked_another_is_still_a_new_request_beside_the_team() -> None:
    request = ask("outage", "now", 1.0, another=Another(objective=TEAM.id.hex, quote="other"))
    plan = decide(queued_team(read=read(requests=[request]), text="the other outage"))
    assert not isinstance(plan.action, PostToTeam)


def test_more_than_one_left_keeps_the_other_requests() -> None:
    """The not-one-left re-ask dropped a request for later said in the same message."""
    answer = ruled_out(excludes=("WIRE_TRANSFER",), quote="id rather not pay by wire")
    text = f"id rather not pay by wire, {TIMING} my balance"
    reading = read(answer=answer, requests=[ask("balance", "after", 0.9)])
    plan = decide(rin(read=reading, active=PLACES, text=text))
    assert (plan.rule, plan.action) == ("answer.not_one_left", Reask())
    assert plan.records == (RecordObjective(intent="balance", background=True),)


# --- an option answer naming no option is checked ------------------

CHOOSE_PAY = active(
    question=question("CHOOSE", ("MONTHLY", "ADVANCE", "NOT_NOW")), gates_write=False
)


def picked(value: str, *, whole: bool = True, quote: str | None = None) -> Answer:
    return Answer(
        kind=AnswerKind.CHOICE, value=value, whole_message=whole, quote=quote, confidence=1.0
    )


def test_a_whole_message_choice_naming_no_option_is_checked_before_delivery() -> None:
    plan = decide(rin(read=read(answer=picked("MONTHLY")), active=CHOOSE_PAY, text=NO_VISIT))
    assert (plan.rule, plan.action) == (
        "answer",
        Deliver(traversal_id=RUN, button="MONTHLY", to_check=True),
    )


def test_a_whole_message_choice_saying_its_label_is_delivered_unchecked() -> None:
    plan = decide(
        rin(read=read(answer=picked("MONTHLY")), active=CHOOSE_PAY, text="the monthly one")
    )
    assert plan.action == Deliver(traversal_id=RUN, button="MONTHLY")


def test_a_quoted_part_choice_is_delivered_unchecked() -> None:
    answer = picked("MONTHLY", whole=False, quote="monthly")
    plan = decide(rin(read=read(answer=answer), active=CHOOSE_PAY, text="monthly, thanks"))
    assert plan.action == Deliver(traversal_id=RUN, button="MONTHLY")


def test_a_typed_confirmation_is_never_a_choice_to_check() -> None:
    plan = decide(rin(read=read(answer=yes()), active=active(gates_write=False), text="sure"))
    assert plan.action == Deliver(traversal_id=RUN, button="yes")


# --- a refused paused objective ends quietly -----------------------

CALL_PAUSED = objective("balance", run=uuid4())
WITH_PAUSED = ObjectiveSet(active=PAY, paused=(CALL_PAUSED,), queued=(), recent=())
PAUSED_REFUSAL = "no need for that call"


def refusal_of(target: Objective = CALL_PAUSED, quote: str = PAUSED_REFUSAL) -> Refusal:
    return Refusal(objective=target.id.hex, quote=quote)


def test_a_refusal_of_a_paused_objective_alone_ends_it_and_asks_again() -> None:
    reading = read(refuses=[refusal_of()])
    plan = decide(rin(read=reading, objectives=WITH_PAUSED, text=PAUSED_REFUSAL))
    assert (plan.rule, plan.action) == ("refused.paused", Reask())
    assert plan.records == (
        EndObjective(objective=CALL_PAUSED.id, traversal_id=CALL_PAUSED.live_run),
    )


def test_a_refusal_beside_an_answer_ends_the_paused_one_and_answers() -> None:
    text = f"monthly, {PAUSED_REFUSAL}"
    reading = read(answer=picked("MONTHLY", whole=False, quote="monthly"), refuses=[refusal_of()])
    plan = decide(rin(read=reading, active=CHOOSE_PAY, objectives=WITH_PAUSED, text=text))
    assert (plan.rule, plan.action) == ("answer", Deliver(traversal_id=RUN, button="MONTHLY"))
    assert plan.records == (
        EndObjective(objective=CALL_PAUSED.id, traversal_id=CALL_PAUSED.live_run),
    )


def test_a_refusal_whose_words_are_not_in_the_message_ends_nothing() -> None:
    reading = read(refuses=[refusal_of(quote="never mind the call")])
    plan = decide(rin(read=reading, objectives=WITH_PAUSED, text=PAUSED_REFUSAL))
    assert not any(isinstance(r, EndObjective) for r in plan.records)


def test_a_refusal_never_ends_the_active_objective() -> None:
    reading = read(refuses=[refusal_of(PAY)])
    plan = decide(rin(read=reading, objectives=WITH_PAUSED, text=PAUSED_REFUSAL))
    assert not any(isinstance(r, EndObjective) for r in plan.records)


def test_a_refusal_of_a_queued_objective_ends_it_without_a_run() -> None:
    queued = objective("outage")
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(queued,), recent=())
    plan = decide(
        rin(read=read(refuses=[refusal_of(queued)]), objectives=objectives, text=PAUSED_REFUSAL)
    )
    assert plan.records == (EndObjective(objective=queued.id, traversal_id=None),)


def test_a_refusal_of_the_active_objective_beside_a_now_request_only_pauses_it() -> None:
    """Real-model eval: "forget the payment for a second, I need to book a visit right now"
    was read with the active objective refused; it is paused, never ended."""
    text = f"{PAUSED_REFUSAL}, show my balance"
    reading = read(requests=[ask("balance", "now", 0.9)], refuses=[refusal_of(PAY)])
    plan = decide(rin(read=reading, active=active(gates_write=False), text=text))
    assert isinstance(plan.action, PauseAndStart)
    assert plan.records == ()


# --- the background lane -------------------------------------------------


def test_the_first_other_request_takes_the_free_lane_the_rest_are_queued() -> None:
    reading = read(requests=[ask("pay"), ask("balance"), ask("outage")])
    plan = decide(idle(read=reading, text="pay, then balance and outage"))
    assert plan.action == Start(intent="pay")
    assert [(r.intent, r.background) for r in plan.records if isinstance(r, RecordObjective)] == [
        ("balance", True),
        ("outage", False),
    ]


def test_after_that_still_takes_the_lane() -> None:
    """ "After that" uses the background lane too."""
    plan = decide(rin(read=read(requests=[ask("balance", "after")])))
    assert plan.action == Reask(noted=True)
    assert plan.records == (RecordObjective(intent="balance", background=True),)


def test_a_taken_lane_queues_every_new_request() -> None:
    busy = objective("outage", run=uuid4())
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(), recent=(), background=busy)
    plan = decide(rin(read=read(requests=[ask("balance", "after")]), objectives=objectives))
    assert plan.records == (RecordObjective(intent="balance"),)


def test_no_front_no_lane() -> None:
    """Nothing in front after the plan (an emergency): requests stay as the plan made them."""
    plan = decide(rin(read=read(requests=[ask("balance")], hazard=True)))
    assert isinstance(plan.action, StartEmergency)
    assert plan.records == ()


def test_the_background_request_asked_for_again_is_already_on_its_way() -> None:
    """A request for the background objective's intent: "after" (or plain) says it is
    already on the list; "now" brings it to the front (`Resume` of its run)."""
    lane_run = uuid4()
    busy = objective("balance", run=lane_run)
    objectives = ObjectiveSet(active=PAY, paused=(), queued=(), recent=(), background=busy)
    repeats = {"balance": RepeatMatch(objective=busy)}
    later = decide(
        rin(read=read(requests=[ask("balance", "after")]), objectives=objectives, repeats=repeats)
    )
    assert (later.rule, later.action) == ("request.after", Reask(already_noted="balance"))
    assert later.records == ()
    now = decide(
        rin(read=read(requests=[ask("balance", "now")]), objectives=objectives, repeats=repeats)
    )
    assert (now.rule, now.action) == ("request.now", Resume(traversal_id=lane_run))
