"""A long conversation with jumps, refusals and idle time, end to end in memory on the toy graphs.

A typed option answer whose option is not said in the message is checked by the model
(`choice_check`) before it reaches the run; only a confirmed choice is delivered. A
refusal of a paused objective ends it quietly (its run is cancelled with no line) and it is
never offered back. Readings and verdicts are constructed; the live
measure is a set of simulator evals.
"""

from datetime import timedelta

import pytest

from engine.conversation.choice_check import ChoiceVerdict
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import (
    Answer,
    AnswerKind,
    Reading,
    Refusal,
    Request,
    When,
)
from engine.domain.traversal import TraversalStatus
from tests.conversation.harness import ChatHarness, texts

PICK = "How would you like to pay?"
OFF_TOPIC = "i dont want to go anywhere"
NOT_CHOSEN = ChoiceVerdict(speaks_of_question=False, chooses_option=False, confidence=0.9)
BACK_OFFER = "Do you want to go back to your earlier request?"


def chose(value: str, *, whole: bool = True, quote: str | None = None) -> Reading:
    return Reading(
        answer=Answer(
            kind=AnswerKind.CHOICE, value=value, whole_message=whole, quote=quote, confidence=1.0
        )
    )


async def _at_pick(chat: ChatHarness) -> str | None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert PICK in texts(started.messages)
    return started.understanding.target_traversal_id if started.understanding else None


# --- fix B: an option answer naming no option is checked --------------------------------


async def test_an_option_the_message_does_not_choose_is_not_delivered(chat: ChatHarness) -> None:
    run = await _at_pick(chat)
    chat.choice.verdicts.append(NOT_CHOSEN)
    reply = await chat.say(OFF_TOPIC, reading=chose("UPI"))
    understanding = reply.understanding
    assert understanding is not None
    assert understanding.rule == "answer.not_chosen"
    assert understanding.model_calls == 2  # the reading and the check
    assert texts(reply.messages).endswith(PICK)
    assert "Pay with" not in texts(reply.messages)
    request = chat.choice.requests[0]
    assert (request.question, request.option, request.text) == (PICK, "UPI", OFF_TOPIC)
    assert request.options == ("UPI", "CARD")
    assert (await chat.traversal(run)).status is TraversalStatus.AWAITING_INPUT


async def test_an_option_the_check_confirms_is_delivered(chat: ChatHarness) -> None:
    await _at_pick(chat)
    reply = await chat.say("the online one", reading=chose("UPI"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer"
    assert "Pay with UPI?" in texts(reply.messages)
    assert len(chat.choice.requests) == 1


@pytest.mark.parametrize("chosen", [False, True])
async def test_the_check_keeps_the_language_the_message_also_asks_for(
    chat: ChatHarness, chosen: bool
) -> None:
    """An option left by elimination beside a language request and a request for
    later is checked as any other; the language is accepted whether or not it is taken."""
    await _at_pick(chat)
    if not chosen:
        chat.choice.verdicts.append(NOT_CHOSEN)
    said = "not the card one, explain it after, and talk in Hindi"
    reading = Reading(
        requested_language="hi",
        answer=Answer(
            kind=AnswerKind.CHOICE,
            value="UPI",
            excludes=["CARD"],
            whole_message=False,
            quote="not the card one",
            confidence=1.0,
        ),
        requests=[
            Request(intent="TOY_EXPLAIN", when=When.AFTER, when_quote="after", confidence=0.9)
        ],
    )
    reply = await chat.say(said, reading=reading)
    assert reply.understanding is not None
    assert reply.understanding.rule == ("answer" if chosen else "answer.not_chosen")
    assert len(chat.choice.requests) == 1
    assert reply.messages[0].reply_language == "hi"
    assert ("Pay with UPI?" in texts(reply.messages)) is chosen


async def test_no_model_answering_the_check_chooses_nothing(chat: ChatHarness) -> None:
    await _at_pick(chat)
    chat.choice.verdicts.append(None)
    reply = await chat.say(OFF_TOPIC, reading=chose("CARD"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer.not_chosen"
    assert texts(reply.messages).endswith(PICK)


async def test_an_option_said_in_the_message_needs_no_check(chat: ChatHarness) -> None:
    await _at_pick(chat)
    reply = await chat.say("UPI please", reading=chose("UPI"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer"
    assert "Pay with UPI?" in texts(reply.messages)
    assert chat.choice.requests == []


async def test_a_request_beside_an_unchosen_option_is_still_kept(chat: ChatHarness) -> None:
    await _at_pick(chat)
    chat.choice.verdicts.append(NOT_CHOSEN)
    reading = chose("UPI").model_copy(
        update={
            "requests": [
                Request(intent="TOY_EXPLAIN", when=When.AFTER, when_quote="later", confidence=0.9)
            ]
        }
    )
    reply = await chat.say("explain it later", reading=reading)
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer.not_chosen"
    assert "Got it. That comes next, after this one." in texts(reply.messages)
    assert texts(reply.messages).endswith(PICK)
    await chat.say("UPI")
    ended = await chat.say("no")
    # Kept in the background, it comes forward with no "shall we?".
    assert texts(ended.messages).endswith("move on to your other request.\nIs that clear?")


# --- fix C: a refused paused objective ends quietly --------------------------------------


async def _explain_paused_by_pay(chat: ChatHarness) -> tuple[str | None, str | None, str]:
    await chat.start()
    explained = await chat.say(button=intent_payload("TOY_EXPLAIN"))
    explain_run = explained.understanding.target_traversal_id if explained.understanding else None
    switched = await chat.say(
        "actually I want to pay now",
        reading=Reading(requests=[Request(intent="TOY_PAY", when=When.NOW, confidence=0.9)]),
    )
    assert switched.understanding is not None
    assert switched.understanding.rule == "request.now"
    pay_run = switched.understanding.target_traversal_id
    explain = await chat.traversal(explain_run)
    assert explain.status is TraversalStatus.AWAITING_INPUT
    return explain_run, pay_run, explain.case_id.hex


async def test_a_refused_paused_objective_ends_quietly_and_is_never_offered_back(
    chat: ChatHarness,
) -> None:
    explain_run, pay_run, explain = await _explain_paused_by_pay(chat)
    refusal = "i dont need the explanation"
    reply = await chat.say(
        refusal, reading=Reading(refuses=[Refusal(objective=explain, quote=refusal)])
    )
    assert reply.understanding is not None
    assert [r.kind for r in reply.understanding.plan.records] == ["EndObjective"]  # type: ignore[union-attr]
    assert "stopped" not in texts(reply.messages).lower()
    assert texts(reply.messages).endswith(PICK)
    assert (await chat.traversal(explain_run)).status is TraversalStatus.CANCELLED
    assert (await chat.traversal(pay_run)).status is TraversalStatus.AWAITING_INPUT
    await chat.say("UPI")
    ended = await chat.say("no")
    assert BACK_OFFER not in texts(ended.messages)
    await chat.delivered()
    await chat.advance(timedelta(hours=2))  # the refused run's question never expires into a line
    assert await chat.delivered() == []


async def test_a_refusal_quote_not_in_the_message_ends_nothing(chat: ChatHarness) -> None:
    explain_run, _, explain = await _explain_paused_by_pay(chat)
    reply = await chat.say(
        "ok", reading=Reading(refuses=[Refusal(objective=explain, quote="no explanation")])
    )
    assert reply.understanding is not None
    assert reply.understanding.plan.records == ()  # type: ignore[union-attr]
    assert (await chat.traversal(explain_run)).status is TraversalStatus.AWAITING_INPUT


async def test_a_refusal_beside_an_answer_ends_the_paused_one_and_answers(
    chat: ChatHarness,
) -> None:
    explain_run, _, explain = await _explain_paused_by_pay(chat)
    text = "UPI, and forget the explanation"
    reading = chose("UPI", whole=False, quote="UPI").model_copy(
        update={"refuses": [Refusal(objective=explain, quote="forget the explanation")]}
    )
    reply = await chat.say(text, reading=reading)
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer"
    assert "Pay with UPI?" in texts(reply.messages)
    assert (await chat.traversal(explain_run)).status is TraversalStatus.CANCELLED
    ended = await chat.say("no")
    assert BACK_OFFER not in texts(ended.messages)


def test_the_choice_is_taken_only_when_every_field_says_so() -> None:
    assert ChoiceVerdict(speaks_of_question=True, chooses_option=True, confidence=0.8).chosen
    assert not ChoiceVerdict(speaks_of_question=True, chooses_option=True, confidence=0.7).chosen
    assert not ChoiceVerdict(speaks_of_question=False, chooses_option=True, confidence=1).chosen
    assert not ChoiceVerdict(speaks_of_question=True, chooses_option=False, confidence=1).chosen
