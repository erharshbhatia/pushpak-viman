"""`HandleTurn` end to end in memory on the toy graphs: form match, the
reading and the rules, the agenda, duplicates, background outcomes.

Readings are constructed; `Unread` stands for every model failing.
"""

import asyncio
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from uuid import UUID

from pydantic import JsonValue

from engine.conversation.payloads import HAZARD_PAYLOAD, intent_payload
from engine.conversation.reader import Attempt, Unread
from engine.conversation.reading import (
    Another,
    Answer,
    AnswerKind,
    Control,
    Reading,
    Request,
    When,
)
from engine.conversation.turn_gateway import InboundMessage
from engine.conversation.understanding import parse_understanding
from engine.domain.case import CaseId, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.contact import ContactId, LinkSource
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import TurnId
from engine.models.port import ModelFailureKind
from tests.conversation.harness import GRAPHS, ChatHarness, chat_harness, choice, texts

HELP = Reading(control=Control.HELP)
DOWN = Unread(
    attempts=(
        Attempt(
            model_id="primary",
            position=0,
            ms=3000,
            model_calls=1,
            failure=ModelFailureKind.TIMEOUT,
        ),
    )
)


def wants(
    intent: str, when: When = When.AFTER, confidence: float = 0.9, quote: str | None = None
) -> Reading:
    return Reading(
        requests=[Request(intent=intent, when=when, when_quote=quote, confidence=confidence)]
    )


async def _pay_until_wait(chat: ChatHarness) -> str:
    started = await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say(button=choice(started.messages, "UPI"))
    confirmed = await chat.say("yes")
    assert confirmed.understanding is not None
    assert confirmed.understanding.target_traversal_id is not None
    return confirmed.understanding.target_traversal_id


async def test_buttons_and_option_labels_skip_the_model(chat: ChatHarness) -> None:
    opened = await chat.start()
    assert texts(opened.messages) == "Hello, welcome to Akasha Compute support!"
    menu = await chat.say("menu", reading=HELP)
    assert menu.understanding is not None
    assert (menu.understanding.rule, menu.understanding.model_calls) == ("control.help", 1)
    started = await chat.say(button=choice(menu.messages, "Toy payment"))
    assert started.understanding is not None
    assert (started.understanding.rule, started.understanding.target_graph) == (
        "form.intent",
        "toy_pay",
    )
    assert "How would you like to pay?" in texts(started.messages)
    picked = await chat.say("upi")
    assert texts(picked.messages) == "Pay with UPI?"
    confirmed = await chat.say("Yes")
    assert confirmed.understanding is not None
    assert (confirmed.understanding.source, confirmed.understanding.rule) == (
        "form",
        "form.option",
    )
    assert confirmed.understanding.model_calls == 0
    traversal = await chat.traversal(confirmed.understanding.target_traversal_id)
    assert traversal.status is TraversalStatus.WAITING_EVENT
    assert chat.reader.requests[-1].text == "menu"


async def test_the_menu_shows_each_intents_menu_label_else_the_workflow_name(
    chat: ChatHarness,
) -> None:
    """`toy_explain` labels its intent "Explain it to me"; `toy_pay` has no label,
    so its choice keeps the graph's title. The emergency graph is not offered by the reading."""
    await chat.start()
    menu = await chat.say("what can you do", reading=HELP)
    labels = [c.label for m in menu.messages for c in m.choices]
    assert labels[:2] == ["Explain it to me", "Toy payment"]
    catalog = [e.intent for e in chat.reader.requests[-1].input.intents]
    assert "TOY_ALARM" not in catalog


async def test_the_stored_turn_record_carries_rule_action_language_and_model_calls(
    chat: ChatHarness,
) -> None:
    await chat.start()
    reply = await chat.say(
        "pay karna hai",
        reading=Reading(requests=[Request(intent="TOY_PAY", confidence=0.9)], language="hi"),
    )
    async with chat.uow_factory() as uow:
        stored = await uow.turns.get(TurnId(reply.turn_id))
    assert stored is not None
    assert stored.understanding is not None
    assert stored.understanding["version"] == 2
    assert stored.understanding["source"] == "model"
    assert stored.understanding["plan"]["rule"] == "request.start"  # type: ignore[index, call-overload]
    assert stored.understanding["plan"]["action"]["kind"] == "Start"  # type: ignore[index, call-overload]
    assert stored.understanding["reading"]["language"] == "hi"  # type: ignore[index, call-overload]
    assert stored.understanding["model_calls"] == 1
    assert stored.understanding["target_graph"] == "toy_pay"


async def test_x6_status_question_during_wait_keeps_the_wait_and_the_callback_completes(
    chat: ChatHarness,
) -> None:
    """A request about a waiting run follows its `turn` edge; the wait and its
    deadline stay; the later event completes it and the reply reaches the outbox."""
    await chat.start()
    tid = await _pay_until_wait(chat)
    before = await chat.traversal(tid)
    status = await chat.say("did it go through?", reading=wants("TOY_PAY"))
    assert status.understanding is not None
    assert (status.understanding.rule, status.understanding.target_graph) == (
        "wait_turn",
        "toy_pay",
    )
    assert texts(status.messages) == "Your payment is still being confirmed."
    after = await chat.traversal(tid)
    assert after.status is TraversalStatus.WAITING_EVENT
    assert before.wait is not None
    assert after.wait is not None
    assert after.wait.deadline_at == before.wait.deadline_at
    await chat.delivered()
    await chat.signal(after.id, source="toy_payment", key="toy-ref")
    assert "Payment received." in texts(await chat.delivered())
    assert (await chat.traversal(tid)).status is TraversalStatus.COMPLETED


async def test_x1_now_pauses_the_active_objective_and_it_is_offered_again_after(
    chat: ChatHarness,
) -> None:
    await chat.start()
    explained = await chat.say(button=intent_payload("TOY_EXPLAIN"))
    explain_run = explained.understanding.target_traversal_id if explained.understanding else None
    assert "Is that clear?" in texts(explained.messages)
    switched = await chat.say("actually I want to pay now", reading=wants("TOY_PAY", When.NOW))
    assert switched.understanding is not None
    assert (switched.understanding.rule, switched.understanding.target_graph) == (
        "request.now",
        "toy_pay",
    )
    assert (await chat.traversal(explain_run)).status is TraversalStatus.AWAITING_INPUT
    await chat.say("UPI")
    ended = await chat.say("no")
    assert "No confirmation arrived; nothing was charged." in texts(ended.messages)
    assert "Do you want to go back to your earlier request?" in texts(ended.messages)
    assert "Toy explanation" not in texts(ended.messages)
    back = await chat.say("yes")
    assert back.understanding is not None
    assert back.understanding.rule == "form.answer"
    assert "Let's go back to what we were doing.\nIs that clear?" in texts(back.messages)
    done = await chat.say("yes", reading=Reading())  # its label is read too
    assert texts(done.messages) == "Glad to help."


async def test_after_runs_the_request_in_the_background_and_hands_it_over_when_the_active_one_ends(
    chat: ChatHarness,
) -> None:
    """ "after this" mid-flow takes the free
    background lane; its question is held until the front request ends, then it comes
    forward with the hand-over line and no "shall we?"."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    noted = await chat.say(
        "also explain it after this", reading=wants("TOY_EXPLAIN", quote="after this")
    )
    assert noted.understanding is not None
    assert noted.understanding.rule == "request.after"
    assert "Got it. That comes next, after this one." in texts(noted.messages)
    assert texts(noted.messages).endswith("How would you like to pay?")
    assert "Is that clear?" not in texts(noted.messages)  # held
    await chat.say("UPI")
    ended = await chat.say("no")
    said = texts(ended.messages)
    assert "Do you want to start on it now?" not in said
    assert said.endswith("Let's move on to your other request.\nIs that clear?")


async def test_several_requests_start_the_first_and_queue_the_rest(chat: ChatHarness) -> None:
    await chat.start()
    reading = Reading(
        requests=[
            Request(intent="TOY_PAY", confidence=0.9),
            Request(intent="TOY_EXPLAIN", confidence=0.9),
        ]
    )
    reply = await chat.say("pay and explain", reading=reading)
    assert reply.understanding is not None
    assert reply.understanding.rule == "request.start"
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(reply.conversation_id))
    assert record is not None
    # The second request takes the background lane; none is left to queue.
    assert record.state.objectives.background is not None
    assert record.state.objectives.queued == ()


async def test_x5_asking_for_the_active_intent_again_says_it_is_already_going_on(
    chat: ChatHarness,
) -> None:
    """The active objective asked for again, typed or tapped, while its run waits
    on a question, is not confirmed as a repeat ("shall we continue it?"): we say we are on it
    and its question is shown again; nothing is delivered to the run."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    first = started.understanding.target_traversal_id if started.understanding else None
    await chat.say("UPI")
    typed = await chat.say("pay my invoice", reading=wants("TOY_PAY", When.NOW))
    tapped = await chat.say(button=intent_payload("TOY_PAY"))
    for again, rule in ((typed, "request.restated"), (tapped, "form.intent")):
        assert again.understanding is not None
        assert again.understanding.rule == rule
        said = texts(again.messages)
        assert "We're in the middle of that already." in said
        assert "Do you want to go on with it?" not in said
        assert said.endswith("Pay with UPI?")
    assert (await chat.traversal(first)).status is TraversalStatus.AWAITING_INPUT
    async with chat.uow_factory() as uow:
        state = await uow.conversation_states.load(ConversationId(tapped.conversation_id))
    assert state is not None
    assert state.state.asking is None


async def test_x4_another_conversations_open_objective_is_confirmed_before_resuming(
    chat: ChatHarness,
) -> None:
    opened = await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    case_id = (await chat.traversal(tid)).case_id
    async with chat.uow_factory() as uow:
        conversation = await uow.conversations.get(ConversationId(opened.conversation_id))
        assert conversation is not None
        await uow.contacts.link_customer(
            ContactId(conversation.contact_id),
            "cust:1",
            tenant_id="default",
            source=LinkSource.CUSTOMER_CONFIRMED,
            now=chat.clock.now(),
        )
        await uow.cases.set_customer_if_unset(case_id, customer_ref="cust:1")
        await uow.commit()
    await chat.say("CARD")
    chat.customer_context.refs = ["cust:1"]
    fresh = await chat.start(new=True)
    assert fresh.conversation_id != opened.conversation_id
    assert "unfinished" not in texts(fresh.messages)
    asked = await chat.say("pay my invoice", reading=wants("TOY_PAY"))
    assert asked.understanding is not None
    assert asked.understanding.rule == "request.repeat"
    assert "This request is already open. Do you want to go on with it?" in texts(asked.messages)
    resumed = await chat.say("yes")
    assert resumed.understanding is not None
    assert resumed.understanding.target_traversal_id == tid
    assert "Pay with CARD?" in texts(resumed.messages)


async def test_a_finished_objective_asked_again_starts_a_new_run(chat: ChatHarness) -> None:
    """No "do it again?" question for what finished."""
    await chat.start()
    tid = await _pay_until_wait(chat)
    await chat.signal((await chat.traversal(tid)).id, source="toy_payment", key="toy-ref")
    again = await chat.say("pay my invoice", reading=wants("TOY_PAY"))
    assert again.understanding is not None
    assert again.understanding.rule == "request.start"
    assert "How would you like to pay?" in texts(again.messages)
    assert again.understanding is not None
    assert again.understanding.target_traversal_id != tid


async def test_x7_unanswered_question_expires_and_closes_truthfully(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    await chat.delivered()
    await chat.advance(timedelta(hours=2))
    closing = texts(await chat.delivered())
    assert "no reply. No payment was made." in closing
    traversal = await chat.traversal(tid)
    assert (traversal.status, traversal.outcome) == (TraversalStatus.COMPLETED, "EXPIRED")


async def test_duplicate_delivery_returns_the_same_reply_without_rerunning(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    first = await chat.say("UPI", msg_id="dup-1")
    version = (await chat.traversal(tid)).version
    second = await chat.say("UPI", msg_id="dup-1")
    assert second.duplicate
    assert not first.duplicate
    assert [m.text for m in second.messages] == [m.text for m in first.messages]
    assert (await chat.traversal(tid)).version == version


async def test_a_redelivered_batch_runs_its_stored_plan_without_reading_again(
    chat: ChatHarness,
) -> None:
    """The plan is stored before dispatch; a crash after that is replayed."""
    opened = await chat.start()
    accepted = await chat.accept_only(
        InboundMessage(channel="cli", user_key="5550000001", channel_msg_id="crash-1", text="pay")
    )
    plan_record: dict[str, JsonValue] = {
        "version": 2,
        "source": "model",
        "model_calls": 1,
        "plan": {"rule": "request.start", "action": {"kind": "Start", "intent": "TOY_PAY"}},
        "act": "Start",
    }
    async with chat.uow_factory() as uow:
        await uow.turns.record_plan(accepted.turn.turn_id, understanding=plan_record)
        await uow.commit()
    retried = await chat.say("pay", msg_id="crash-1")
    assert retried.understanding is not None
    assert retried.understanding.rule == "request.start"
    assert "How would you like to pay?" in texts(retried.messages)
    assert chat.reader.requests == []
    assert retried.conversation_id == opened.conversation_id


async def test_the_model_reads_danger_and_the_paused_run_is_offered_after(
    chat: ChatHarness,
) -> None:
    """The emergency graph starts; the open run is paused, not cancelled, and
    offered again in words when the emergency graph ends."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    alarm = await chat.say("there is smoke coming from the rack", reading=Reading(hazard=True))
    assert alarm.understanding is not None
    assert (alarm.understanding.rule, alarm.understanding.target_graph) == (
        "hazard.model",
        "toy_alarm",
    )
    assert "Are you safe now?" in texts(alarm.messages)
    assert (await chat.traversal(tid)).status is TraversalStatus.AWAITING_INPUT
    back = await chat.say("yes")
    assert "Do you want to go back to your earlier request?" in texts(back.messages)
    resumed = await chat.say("yes")
    assert "Let's go back to what we were doing.\nHow would you like to pay?" in texts(
        resumed.messages
    )


async def test_declining_the_paused_objective_in_words_cancels_its_run(
    chat: ChatHarness,
) -> None:
    """`paused_dropped_in_words`: "no" to going back to a paused objective ends its
    run through the runtime's cancel, and its objective closes with it."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    await chat.say("there is smoke coming from the rack", reading=Reading(hazard=True))
    back = await chat.say("yes")
    assert "Do you want to go back to your earlier request?" in texts(back.messages)
    declined = await chat.say(
        "no, leave the payment",
        reading=Reading(
            answer=Answer(kind=AnswerKind.CONFIRM, value="no", whole_message=True, confidence=1)
        ),
    )
    assert declined.understanding is not None
    assert (declined.understanding.rule, declined.understanding.act) == ("answer", "Cancel")
    # The plain line (no title), then the menu: nothing else is up next.
    assert texts(declined.messages).startswith("That's fine.")
    assert "What would you like to do instead?" in texts(declined.messages)
    assert "Toy payment" not in texts(declined.messages)
    paused = await chat.traversal(tid)
    assert paused.status is TraversalStatus.CANCELLED
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(paused.case_id)
        state = await uow.conversation_states.load(ConversationId(declined.conversation_id))
    assert case is not None
    assert case.status is CaseStatus.CLOSED
    assert state is not None
    assert paused.case_id not in (*state.state.objectives.paused, state.state.objectives.active)


async def test_model_down_the_word_screen_starts_the_emergency(chat: ChatHarness) -> None:
    await chat.start()
    alarm = await chat.say("there is smoke coming from the rack", reading=DOWN)
    assert alarm.understanding is not None
    assert (alarm.understanding.source, alarm.understanding.rule) == ("screen", "hazard.screen")
    assert alarm.understanding.screen
    assert alarm.understanding.model_calls == 1
    assert "Are you safe now?" in texts(alarm.messages)


async def test_model_down_without_a_hit_reasks_with_an_emergency_button(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    reply = await chat.say("upi or whatever", reading=DOWN)
    assert reply.understanding is not None
    assert reply.understanding.rule == "model_down"
    assert "had trouble reading that" in texts(reply.messages)
    assert texts(reply.messages).endswith("How would you like to pay?")
    button = choice(reply.messages, "This is an emergency")
    assert button == HAZARD_PAYLOAD
    alarm = await chat.say(button=button)
    assert alarm.understanding is not None
    assert alarm.understanding.rule == "form.hazard_button"
    assert "Are you safe now?" in texts(alarm.messages)


async def test_alarm_words_the_model_reads_as_safe_never_start_the_emergency(
    chat: ChatHarness,
) -> None:
    await chat.start()
    reply = await chat.say("the fire drill fee on my account is wrong", reading=wants("TOY_PAY"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "request.start"
    assert reply.understanding.target_graph == "toy_pay"


async def test_a_request_for_a_person_is_declined_when_the_workflow_does_not_allow_it(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    reply = await chat.say("let me talk to a person", reading=Reading(control=Control.HUMAN))
    assert reply.understanding is not None
    assert reply.understanding.rule == "control.human_unavailable"
    assert "Nobody is free to take this" in texts(reply.messages)
    assert texts(reply.messages).endswith("How would you like to pay?")


async def test_unclear_never_starts_a_run(chat: ChatHarness) -> None:
    await chat.start()
    unclear = await chat.say("hmm", reading=wants("TOY_PAY", confidence=0.6))
    assert unclear.understanding is not None
    assert unclear.understanding.rule == "unclear"
    assert unclear.understanding.target_traversal_id is None
    assert "Which of these do you mean?" in texts(unclear.messages)
    menu = await chat.say("pay?", reading=wants("TOY_PAY", confidence=0.5))
    assert menu.understanding is not None
    assert (menu.understanding.rule, menu.understanding.target_traversal_id) == (
        "unclear.menu",
        None,
    )


async def test_a_partial_yes_is_delivered_where_the_confirmation_gates_no_write(
    chat: ChatHarness,
) -> None:
    """toy_pay's CONFIRM leads to no confirmed ACT, so a "yes" with more said
    is still the answer (a gating one re-asks: `test_rules`, `test_confirmation_gates`)."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say(button=choice(started.messages, "UPI"))
    partial = Answer(
        kind=AnswerKind.CONFIRM, value="yes", whole_message=False, confidence=0.9, quote="yes"
    )
    reply = await chat.say("yes but what does it cost?", reading=Reading(answer=partial))
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer"
    tid = reply.understanding.target_traversal_id
    assert (await chat.traversal(tid)).status is TraversalStatus.WAITING_EVENT


async def test_stop_cancels_an_idle_run_but_not_one_in_flight(chat: ChatHarness) -> None:
    await chat.start()
    waiting = await _pay_until_wait(chat)
    refused = await chat.say("stop it", reading=Reading(control=Control.STOP))
    assert "can't be changed any more" in texts(refused.messages)
    assert (await chat.traversal(waiting)).status is TraversalStatus.WAITING_EVENT
    started = await chat.say("explain it now", reading=wants("TOY_EXPLAIN", When.NOW))
    tid = started.understanding.target_traversal_id if started.understanding else None
    stopped = await chat.say("cancel that", reading=Reading(control=Control.STOP))
    # The workflow's title is not shown; the paused one is next up.
    assert "That's fine." in texts(stopped.messages)
    assert "Toy explanation" not in texts(stopped.messages)
    assert (await chat.traversal(tid)).status is TraversalStatus.CANCELLED


# --- greetings and no cold exit -----------------------------------------


def _greets(**fields: object) -> Reading:
    return Reading.model_validate({"greets": True, **fields})


async def test_a_greeting_alone_gets_a_welcome_and_the_menu_never_unclear(
    chat: ChatHarness,
) -> None:
    await chat.start()
    hello = await chat.say("hi", reading=_greets())
    assert hello.understanding is not None
    assert hello.understanding.rule == "greeting.menu"
    assert texts(hello.messages).startswith("Hello! What can I do for you today?")
    assert "didn't follow" not in texts(hello.messages)
    again = await chat.say("hello", reading=_greets())
    assert again.understanding is not None
    assert again.understanding.rule == "greeting.menu"
    assert texts(again.messages).startswith("You can choose from these topics:")
    # Greetings never count as unclear: an unclear message next is still a first one.
    unclear = await chat.say("hmm", reading=Reading())
    assert unclear.understanding is not None
    assert unclear.understanding.rule in {"unclear", "unclear.menu"}


async def test_a_greeting_mid_workflow_asks_the_question_again(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    hello = await chat.say("hello", reading=_greets())
    assert hello.understanding is not None
    assert hello.understanding.rule == "greeting.reask"
    assert texts(hello.messages).startswith("Hello!")
    assert texts(hello.messages).endswith("How would you like to pay?")


async def test_a_greeting_with_a_request_is_the_request(chat: ChatHarness) -> None:
    await chat.start()
    reading = _greets(requests=[{"intent": "TOY_PAY", "confidence": 0.9}], wants=True)
    started = await chat.say("hi, I want to pay", reading=reading)
    assert started.understanding is not None
    assert started.understanding.rule == "request.start"
    assert "How would you like to pay?" in texts(started.messages)


async def test_a_stop_with_a_want_stops_and_starts_the_want(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    reading = Reading(
        control=Control.STOP,
        wants=True,
        requests=[Request(intent="TOY_EXPLAIN", when=When.NOW, confidence=0.9)],
    )
    switched = await chat.say("don't want to pay, explain instead", reading=reading)
    assert switched.understanding is not None
    assert switched.understanding.rule == "control.stop_start"
    assert switched.understanding.target_graph == "toy_explain"
    assert (await chat.traversal(tid)).status is TraversalStatus.CANCELLED
    # No stop line; the new request's acknowledgement comes first.
    assert texts(switched.messages).startswith("Of course, let me help you with that.")
    assert "That's fine." not in texts(switched.messages)
    assert "stopped" not in texts(switched.messages)
    assert "Toy payment" not in texts(switched.messages)


async def test_a_stop_alone_asks_what_to_do_instead_with_the_menu(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    stopped = await chat.say("don't want this", reading=Reading(control=Control.STOP))
    assert stopped.understanding is not None
    assert stopped.understanding.rule == "control.stop"
    body = texts(stopped.messages)
    assert body.startswith("That's fine.")
    assert "What would you like to do instead?" in body
    assert "stopped Toy" not in body


async def test_help_and_repeat_show_the_question_again(chat: ChatHarness) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    helped = await chat.say("what can you do?", reading=HELP)
    assert "Here are the things I can do for you:" in texts(helped.messages)
    assert texts(helped.messages).endswith("How would you like to pay?")
    repeated = await chat.say("say that again", reading=Reading(control=Control.REPEAT))
    assert texts(repeated.messages) == "How would you like to pay?"


async def test_stale_button_is_re_asked_not_guessed(chat: ChatHarness) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    upi = choice(started.messages, "UPI")
    await chat.say(button=upi)
    stale = await chat.say(button=upi)
    assert "You can't choose that option any more." in texts(stale.messages)
    assert "Pay with UPI?" in texts(stale.messages)


async def test_a_turn_that_fails_is_closed_with_an_apology_and_does_not_block(
    chat: ChatHarness,
) -> None:
    """A turn whose handling raises (here: typed text with no reading queued) gets an
    apology, is marked processed with the failure recorded, and the next turn is handled."""
    await chat.start()
    failed = await chat.say("some free text nobody can read")
    assert "had a problem with that message" in texts(failed.messages)
    async with chat.uow_factory() as uow:
        stored = await uow.turns.get(TurnId(failed.turn_id))
    assert stored is not None
    assert stored.processed_at is not None
    record = parse_understanding(stored.understanding)
    assert record is not None
    assert (record.act, record.failure) == ("ABANDONED", "NoReadingQueued")
    menu = await chat.say("menu", reading=HELP)
    assert menu.understanding is not None
    assert menu.understanding.rule == "control.help"


async def test_two_concurrent_turns_of_one_conversation_never_both_hold_the_lease(
    chat: ChatHarness,
) -> None:
    await chat.start()
    chat.reader.readings.extend([HELP, HELP])
    first, second = await asyncio.gather(chat.say("menu"), chat.say("menu"))
    handled = [r for r in (first, second) if not r.queued]
    assert handled
    async with chat.uow_factory() as uow:
        pending = await uow.turns.list_pending(ConversationId(first.conversation_id), limit=10)
    assert pending == []


async def test_turn_wake_reply_is_not_duplicated_by_per_checkpoint_enqueue(
    chat: ChatHarness,
) -> None:
    """The INFORM of a turn's wake is enqueued with its checkpoint; the turn's own
    reply carries it too (the sync answer) but writes no second row, and keeps the order."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    await chat.delivered()
    advice = "Stay away from the rack and leave the room if it is safe."
    reply = await chat.say(
        "there is smoke coming from the rack", msg_id="smoke-1", reading=Reading(hazard=True)
    )
    assert [m.text for m in reply.messages] == [advice, "Are you safe now?"]
    printed = [m.text for m in await chat.delivered()]
    assert printed == [advice, "Are you safe now?"]
    again = await chat.say("there is smoke coming from the rack", msg_id="smoke-1")
    assert again.duplicate
    assert [m.text for m in again.messages] == [advice, "Are you safe now?"]
    assert await chat.delivered() == []


async def test_a_request_for_a_person_goes_to_a_workflow_that_allows_it(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_EXPLAIN"))
    reply = await chat.say("can I talk to someone", reading=Reading(control=Control.HUMAN))
    assert reply.understanding is not None
    assert reply.understanding.rule == "control.human_passed"
    assert "Connecting you to a person." in texts(reply.messages)
    catalog = [e.intent for e in chat.reader.requests[-1].input.intents]
    assert "TOY_PERSON" not in catalog


async def test_a_menu_button_never_switches_away_from_the_active_objective(
    chat: ChatHarness,
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    queued = await chat.say(button=intent_payload("TOY_EXPLAIN"))
    assert queued.understanding is not None
    assert (queued.understanding.rule, queued.understanding.action_kind) == (
        "form.intent",
        "Reask",
    )
    assert texts(queued.messages).endswith("How would you like to pay?")


async def test_stop_to_the_conversations_question_closes_it(chat: ChatHarness) -> None:
    """Review 4: a typed stop to the conversation's own question answers it (a later "yes"
    must not act on it)."""
    await _open_elsewhere(chat)
    asked = await chat.say("pay my invoice", reading=wants("TOY_PAY", When.NOW))
    assert asked.understanding is not None
    assert asked.understanding.rule == "request.repeat"
    stopped = await chat.say("forget it", reading=Reading(control=Control.STOP))
    assert stopped.understanding is not None
    assert stopped.understanding.rule == "control.stop"
    async with chat.uow_factory() as uow:
        state = await uow.conversation_states.load(ConversationId(stopped.conversation_id))
    assert state is not None
    assert state.state.asking is None


async def _open_elsewhere(chat: ChatHarness) -> str | None:
    """The customer's TOY_PAY objective left open on another conversation; a new one is
    open now. Returns the open run."""
    opened = await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    case_id = (await chat.traversal(tid)).case_id
    async with chat.uow_factory() as uow:
        conversation = await uow.conversations.get(ConversationId(opened.conversation_id))
        assert conversation is not None
        await uow.contacts.link_customer(
            ContactId(conversation.contact_id),
            "cust:1",
            tenant_id="default",
            source=LinkSource.CUSTOMER_CONFIRMED,
            now=chat.clock.now(),
        )
        await uow.cases.set_customer_if_unset(case_id, customer_ref="cust:1")
        await uow.commit()
    await chat.say("CARD")
    chat.customer_context.refs = ["cust:1"]
    await chat.start(new=True)
    return tid


async def test_yes_with_the_same_request_continues_the_open_objective(chat: ChatHarness) -> None:
    """`repeat_confirmed_runs_again`: a partial yes beside a request for the same
    intent agrees to the repeat question; before, the same question was asked again
    for ever."""
    tid = await _open_elsewhere(chat)
    asked = await chat.say("pay my invoice", reading=wants("TOY_PAY", When.NOW))
    assert asked.understanding is not None
    assert asked.understanding.rule == "request.repeat"
    reading = Reading(
        answer=Answer(
            kind=AnswerKind.CONFIRM, value="yes", whole_message=False, quote="yes", confidence=1.0
        ),
        requests=[Request(intent="TOY_PAY", when=When.NOW, confidence=1.0)],
        wants=True,
    )
    again = await chat.say("yes, that one", reading=reading)
    assert again.understanding is not None
    assert again.understanding.rule == "answer.same_request"
    assert again.understanding.target_traversal_id == tid
    assert "Pay with CARD?" in texts(again.messages)
    async with chat.uow_factory() as uow:
        state = await uow.conversation_states.load(ConversationId(again.conversation_id))
    assert state is not None
    assert state.state.asking is None


async def test_the_conversations_question_is_asked_a_third_time_by_button(
    chat: ChatHarness,
) -> None:
    """The same conversation question is not asked a third time in a row in words."""
    await _open_elsewhere(chat)
    asked = await chat.say("pay my invoice", reading=wants("TOY_PAY", When.NOW))
    assert "Do you want to go on with it?" in texts(asked.messages)
    off = Reading(
        answer=Answer(kind=AnswerKind.VALUE, value="hmm", whole_message=True, confidence=0.9)
    )
    second = await chat.say("hmm", reading=off)
    assert second.understanding is not None
    assert second.understanding.rule == "answer.not_fitting"
    assert "tap Yes" not in texts(second.messages)
    third = await chat.say("hmm", reading=off)
    assert third.understanding is not None
    assert third.understanding.rule == "asking.by_button"
    assert texts(third.messages).startswith("Please tap Yes below to continue, or No to stop.")
    assert "Do you want to go on with it?" in texts(third.messages)
    tapped = await chat.say(button=choice(third.messages, "Yes"))
    assert "Pay with CARD?" in texts(tapped.messages)


async def test_declining_help_with_nothing_in_progress_closes_without_the_menu(
    chat: ChatHarness,
) -> None:
    """ "no help needed from you" got the menu again."""
    await chat.start()
    reply = await chat.say("no help needed from you", reading=Reading(control=Control.STOP))
    assert reply.understanding is not None
    assert reply.understanding.rule == "control.close"
    assert texts(reply.messages) == "All right. Write here any time you need something."
    assert not any(m.choices for m in reply.messages)
    assert reply.messages[0].end_call


async def test_unclear_and_out_of_scope_menus_are_never_identical_twice_in_a_row(
    chat: ChatHarness,
) -> None:
    """Every unclear turn got the same menu, word for word."""
    await chat.start()
    out_of_scope = Reading(
        requests=[Request(intent="other", when=When.NOW, confidence=1.0)], wants=True
    )
    replies = [
        await chat.say("and why wouldnt i", reading=Reading()),
        await chat.say("lend me some cash", reading=out_of_scope),
        await chat.say("write a poem for me", reading=out_of_scope),
        await chat.say("hmm", reading=Reading()),
    ]
    rules = [r.understanding.rule for r in replies if r.understanding is not None]
    assert rules == ["unclear.menu", "no_intent", "no_intent", "unclear.menu"]
    said = [texts(r.messages) for r in replies]
    assert said[0].startswith("Sorry, I didn't follow that.")
    assert "Sorry, that is not something I can do here." in said[1]
    assert "Sorry, that is not something I can do here." in said[2]
    assert all(a != b for a, b in pairwise(said))
    # Help asked for is the plain menu and starts the count again.
    helped = await chat.say("menu", reading=Reading(control=Control.HELP))
    after = await chat.say("hmm", reading=Reading())
    assert texts(helped.messages).startswith("Here are the things I can do for you:")
    assert texts(after.messages).startswith("Sorry, I didn't follow that.")


# --- a sentence is not the value of a patterned question (answer.unfit) ----------

PATTERNED_GRAPH = """
graph: {id: toy_ref, version: 1, kind: ROOT, title: Toy reference}
intents:
  - id: TOY_REF
    description: Customer gives a reference
    examples: {en: ["look up my reference"]}
    buttons: [menu.toy_ref]
    menu_label: {en: "Look up a reference"}
requires: {channels: [CLI]}
context:
  ref: {type: string, source: CUSTOMER}
entry: ask_ref
defaults: {prompt_ttl: 1h, on_prompt_expired: done}
nodes:
  ask_ref:
    type: COLLECT
    prompt: ask_ref
    retry_prompts: {2: ask_ref_again}
    slot: {name: ref, type: string, extract: pattern, pattern: '^\\d{9,11}$'}
    max_attempts: 3
    save_as: ctx.ref
    edges: {next: done, exhausted: done}
  done: {type: COMPLETE, outcome: DONE}
responses:
  ask_ref: {mode: TEMPLATE, text: {en: {default: "Your reference number?"}}}
  ask_ref_again: {mode: TEMPLATE, text: {en: {default: "That is not right. Your reference?"}}}
"""


def _whole(text: str) -> Reading:
    value = Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=1.0)
    return Reading(answer=value)


async def test_a_sentence_for_a_patterned_question_is_asked_again_then_delivered(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """Live chat: a sentence read as the whole value of a question whose slot declares a
    pattern was delivered and used up one of the workflow's attempts. Nothing in it can fit
    the pattern, so it is asked again (no attempt used), up to `max_unfit_answers` (2) times
    in a row; then it is delivered and the workflow's own retry takes over."""
    (tmp_path / "toy_ref").mkdir()
    (tmp_path / "toy_ref" / "graph.yaml").write_text(PATTERNED_GRAPH, encoding="utf-8")
    sentence = "i would like to understand why my node was stopped"
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=tmp_path) as chat:
        await chat.start()
        started = await chat.say(button=intent_payload("TOY_REF"))
        tid = started.understanding.target_traversal_id if started.understanding else None
        assert texts(started.messages).endswith("Your reference number?")
        for _ in range(2):
            held = await chat.say(sentence, reading=_whole(sentence))
            assert held.understanding is not None
            assert held.understanding.rule == "answer.unfit"
            assert texts(held.messages) == (
                "Please answer this question first so that we can continue.\nYour reference number?"
            )
            prompt = (await chat.traversal(tid)).prompt
            assert prompt is not None
            assert prompt.question.attempt == 1
        delivered = await chat.say(sentence, reading=_whole(sentence))
        assert delivered.understanding is not None
        assert delivered.understanding.rule == "answer"
        assert texts(delivered.messages).endswith("That is not right. Your reference?")
        spaced = await chat.say("123 456 7890", reading=_whole("123 456 7890"))
        assert spaced.understanding is not None
        assert spaced.understanding.rule == "answer"
        assert (await chat.traversal(tid)).status is TraversalStatus.COMPLETED
        async with chat.uow_factory() as uow:
            state = await uow.conversation_states.load(ConversationId(spaced.conversation_id))
        assert state is not None
        assert state.state.unfit_answers == 0


async def _active_objective(chat: ChatHarness, conversation_id: UUID) -> str:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(conversation_id))
    assert record is not None
    assert record.state.objectives.active is not None
    return record.state.objectives.active.hex


def another(intent: str, objective: str, quote: str) -> Reading:
    return Reading(
        requests=[
            Request(
                intent=intent,
                when=When.NOW,
                confidence=0.95,
                another=Another(objective=objective, quote=quote),
            )
        ]
    )


async def test_f3_the_same_request_for_another_thing_replaces_the_run_without_a_stop_line(
    chat: ChatHarness,
) -> None:
    """The old run ends (no "stopped" line, no next-up question), a new
    objective of the same intent starts and asks its own first question; the old objective
    is closed and recallable."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    old_run = started.understanding.target_traversal_id
    old = await _active_objective(chat, started.conversation_id)

    replaced = await chat.say(
        "pay for another account", reading=another("TOY_PAY", old, "another account")
    )

    assert replaced.understanding is not None
    assert replaced.understanding.rule == "request.another"
    assert (await chat.traversal(old_run)).status is TraversalStatus.CANCELLED
    new_run = replaced.understanding.target_traversal_id
    assert new_run is not None
    assert new_run != old_run
    reply = texts(replaced.messages)
    assert "stopped" not in reply.lower()
    assert "already open" not in reply.lower()
    assert reply.endswith("How would you like to pay?")
    assert await _active_objective(chat, started.conversation_id) != old
    async with chat.uow_factory() as uow:
        case = await uow.cases.get(CaseId(UUID(old)))
    assert case is not None
    assert case.status is CaseStatus.CLOSED


async def test_f3_the_reading_sees_what_the_active_run_serves(chat: ChatHarness) -> None:
    """The active objective's line shows the run's short values the customer gave
    (`serving`), so the reading can tell the same request from another of its kind; a run
    with nothing yet shows no `serving`."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say("hello", reading=Reading(greets=True))
    assert _objective_lines(chat) == [_line_without_serving(chat)]
    await chat.say(button=choice(started.messages, "UPI"))
    await chat.say("pay for another account", reading=Reading(greets=True))
    (line,) = _objective_lines(chat)
    assert line["serving"] == {"method": "UPI"}
    assert line["details"] == {}


def _objective_lines(chat: ChatHarness) -> list[dict[str, JsonValue]]:
    lines = chat.reader.requests[-1].input.context()["objectives"]
    assert isinstance(lines, list)
    return lines


def _line_without_serving(chat: ChatHarness) -> dict[str, JsonValue]:
    (line,) = _objective_lines(chat)
    assert "serving" not in line
    return line


async def test_f3_an_unquoted_another_is_the_same_request_restated(chat: ChatHarness) -> None:
    """The quote is not in the message: `another` is dropped and the reply says we are on it."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    old = await _active_objective(chat, started.conversation_id)
    again = await chat.say("pay my invoice", reading=another("TOY_PAY", old, "another account"))
    assert again.understanding is not None
    assert again.understanding.rule == "request.restated"
    assert started.understanding is not None
    run = await chat.traversal(started.understanding.target_traversal_id)
    assert run.status is TraversalStatus.AWAITING_INPUT


# --- the deeper reading before "already working on it" --------


async def test_the_deeper_reading_decides_before_we_say_we_are_on_it(
    chat: ChatHarness,
) -> None:
    """The quick reading takes "another account" for the same request again (which would say
    we are on it); the deeper reading tells it is another one, so the run is replaced."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    old_run = started.understanding.target_traversal_id
    old = await _active_objective(chat, started.conversation_id)
    chat.second.readings.append(another("TOY_PAY", old, "another account"))
    same = Reading(requests=[Request(intent="TOY_PAY", when=When.NOW, confidence=0.95)])

    replaced = await chat.say("pay for another account", reading=same)

    assert replaced.understanding is not None
    assert replaced.understanding.rule == "request.another"
    assert [r.text for r in chat.second.requests] == ["pay for another account"]
    assert (await chat.traversal(old_run)).status is TraversalStatus.CANCELLED
    assert "already open" not in texts(replaced.messages).lower()


async def test_a_failed_deeper_reading_keeps_the_first_plan(chat: ChatHarness) -> None:
    """No deeper reading (a failure, no time left): the restated request stands, the run keeps its question."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    same = Reading(requests=[Request(intent="TOY_PAY", when=When.NOW, confidence=0.95)])

    again = await chat.say("pay my invoice", reading=same)

    assert again.understanding is not None
    assert again.understanding.rule == "request.restated"
    assert len(chat.second.requests) == 1
    run = await chat.traversal(started.understanding.target_traversal_id)
    assert run.status is TraversalStatus.AWAITING_INPUT


async def test_only_the_restated_path_reads_again(chat: ChatHarness) -> None:
    """A message the quick reading already decides (here: another one) is never read twice."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    old = await _active_objective(chat, started.conversation_id)

    replaced = await chat.say(
        "pay for another account", reading=another("TOY_PAY", old, "another account")
    )

    assert replaced.understanding is not None
    assert replaced.understanding.rule == "request.another"
    assert chat.second.requests == []


async def test_an_answer_beside_the_same_request_is_read_again(chat: ChatHarness) -> None:
    """The quick reading takes "pay by card for another account" as the answer CARD beside a
    request for the same workflow; the deeper reading says it is another one: the run is
    replaced and CARD is not delivered to the old run."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    old_run = started.understanding.target_traversal_id
    old = await _active_objective(chat, started.conversation_id)
    chat.second.readings.append(another("TOY_PAY", old, "another account"))
    card = Answer(kind=AnswerKind.CHOICE, value="CARD", whole_message=True, confidence=0.9)
    both = Reading(answer=card, requests=[Request(intent="TOY_PAY", refers_to=old, confidence=0.9)])

    replaced = await chat.say("pay by card for another account", reading=both)

    assert replaced.understanding is not None
    assert replaced.understanding.rule == "request.another"
    assert len(chat.second.requests) == 1
    assert (await chat.traversal(old_run)).status is TraversalStatus.CANCELLED


async def test_a_plain_answer_is_never_read_again(chat: ChatHarness) -> None:
    """An answer with no request for the same workflow is delivered on the quick reading."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    card = Answer(kind=AnswerKind.CHOICE, value="CARD", whole_message=True, confidence=0.9)

    answered = await chat.say("I will use the card one", reading=Reading(answer=card))

    assert answered.understanding is not None
    assert answered.understanding.rule == "answer"
    assert chat.second.requests == []


async def test_a_yes_no_question_in_a_called_graph_that_gates_nothing_is_replaced(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A yes/no question asked two called graphs deep whose yes leads to no write does not gate a
    write, so "another one" replaces the run instead of "we're already working on it"."""
    async with _sequence_chat(tmp_path, frozen_clock, seeded_ids) as chat:
        await chat.start()
        started = await chat.say(button=intent_payload("TOY_VIEW"))
        assert started.understanding is not None
        old_run = started.understanding.target_traversal_id
        old = await _active_objective(chat, started.conversation_id)
        signing = await chat.say(NUMBER, reading=_number())
        assert texts(signing.messages) == SIGN_IN

        replaced = await chat.say(
            "show another document", reading=another("TOY_VIEW", old, "another document")
        )

        assert replaced.understanding is not None
        assert replaced.understanding.rule == "request.another"
        assert (await chat.traversal(old_run)).status is TraversalStatus.CANCELLED
        assert texts(replaced.messages).endswith(ASK_NUMBER)


# --- two requests, a bare value, a greeting -------------

SEQUENCE_GRAPHS = Path(__file__).parent / "fixtures" / "sequence_graphs"
NUMBER = "5550123456"
ASK_NUMBER = "Your number?"
SIGN_IN = "May I send a code to sign you in?"
BACK_OFFER = "Do you want to go back to your earlier request?"


@asynccontextmanager
async def _sequence_chat(
    tmp_path: Path, clock: FrozenClock, ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    """The toy graphs plus `toy_view`, whose yes/no question is asked two called graphs deep."""
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(SEQUENCE_GRAPHS, graphs, dirs_exist_ok=True)
    async with chat_harness(clock, ids, graphs_dir=graphs) as chat:
        yield chat


async def _view_then_explain(chat: ChatHarness) -> tuple[UUID, str]:
    """One message asks for both: the view starts and asks for the number, the explanation
    starts in the background with its question held. Returns the conversation
    and the background objective's id."""
    await chat.start()
    both = Reading(
        requests=[
            Request(intent="TOY_VIEW", confidence=0.9),
            Request(intent="TOY_EXPLAIN", confidence=0.9),
        ]
    )
    started = await chat.say("show my document and also explain it", reading=both)
    assert started.understanding is not None
    assert started.understanding.rule == "request.start"
    assert texts(started.messages).endswith(ASK_NUMBER)
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(started.conversation_id))
    assert record is not None
    assert record.state.objectives.queued == ()
    background = record.state.objectives.background
    assert background is not None
    return started.conversation_id, background.hex


def _number(*requests: Request) -> Reading:
    value = Answer(kind=AnswerKind.VALUE, value=NUMBER, whole_message=True, confidence=1.0)
    return Reading(answer=value, requests=list(requests), wants=bool(requests))


async def test_a_bare_number_answers_the_question_not_the_queued_request(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """The number typed at the active request's question was also
    read as a request for the queued one (refers_to it, the number as its detail), and the
    queued workflow started "now", pausing the one that asked. The number is the answer: the asking run walks on and the other request stays queued."""
    async with _sequence_chat(tmp_path, frozen_clock, seeded_ids) as chat:
        conversation, queued = await _view_then_explain(chat)
        echoed = Request(
            intent="TOY_EXPLAIN", refers_to=queued, details={"ref": NUMBER}, confidence=0.9
        )
        answered = await chat.say(NUMBER, reading=_number(echoed))
        assert answered.understanding is not None
        assert (answered.understanding.rule, answered.understanding.target_graph) == (
            "answer",
            "toy_view",
        )
        assert texts(answered.messages) == SIGN_IN
        async with chat.uow_factory() as uow:
            record = await uow.conversation_states.load(ConversationId(conversation))
        assert record is not None
        background = record.state.objectives.background
        assert background is not None
        assert background.hex == queued
        assert record.state.objectives.paused == ()


async def _resumed_at_sign_in(chat: ChatHarness) -> str:
    """The view is paused for the explanation ("now"), the explanation ends, the customer
    takes up the view again and gives the number: its yes/no question, asked two called
    graphs deep, is pending. Returns the view's run."""
    _, queued = await _view_then_explain(chat)
    now = Request(intent="TOY_EXPLAIN", refers_to=queued, when=When.NOW, confidence=0.9)
    switched = await chat.say("explain it now", reading=Reading(requests=[now]))
    assert switched.understanding is not None
    assert switched.understanding.rule == "request.now"
    ended = await chat.say("yes", reading=Reading())
    assert texts(ended.messages).endswith(BACK_OFFER)
    back = await chat.say("yes")
    assert back.understanding is not None
    assert back.understanding.action_kind == "Resume"
    assert texts(back.messages).endswith(ASK_NUMBER)
    asked = await chat.say(NUMBER, reading=_number())
    assert asked.understanding is not None
    assert asked.understanding.rule == "answer"
    assert texts(asked.messages) == SIGN_IN
    run = asked.understanding.target_traversal_id
    assert run is not None
    return run


async def test_a_greeting_at_a_resumed_runs_nested_question_asks_it_again(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A sequence seen live: "hello" right after the
    resumed run asked its yes/no question inside called graphs gets the question again,
    never the menu; the run still waits for the answer and then finishes."""
    async with _sequence_chat(tmp_path, frozen_clock, seeded_ids) as chat:
        run = await _resumed_at_sign_in(chat)
        hello = await chat.say("hello", reading=Reading(greets=True))
        assert hello.understanding is not None
        assert hello.understanding.rule == "greeting.reask"
        assert texts(hello.messages) == f"Hello!\n{SIGN_IN}"
        assert "help with" not in texts(hello.messages)
        assert (await chat.traversal(run)).status is TraversalStatus.AWAITING_INPUT
        done = await chat.say("yes")
        assert "Here is your document." in texts(done.messages)
        assert (await chat.traversal(run)).status is TraversalStatus.COMPLETED


async def test_an_unread_message_at_a_resumed_runs_nested_question_asks_it_again(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """When no model reads the message (the stage reply took 37 s), the pending
    question is asked again with the emergency button, never the menu."""
    async with _sequence_chat(tmp_path, frozen_clock, seeded_ids) as chat:
        run = await _resumed_at_sign_in(chat)
        unread = await chat.say("hello", reading=DOWN)
        assert unread.understanding is not None
        assert unread.understanding.rule == "model_down"
        assert texts(unread.messages).endswith(SIGN_IN)
        assert "help with" not in texts(unread.messages)
        assert (await chat.traversal(run)).status is TraversalStatus.AWAITING_INPUT
