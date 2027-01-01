"""A value given earlier is offered once in a run. A called graph takes it and
returns nothing of it; the next called graph asks for another one and must ask plainly,
whether the offer was kept or declined. No model proposes anything here (the placer returns
an empty placement): the offer comes from the questions' own declarations."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from engine.conversation.payloads import intent_payload
from engine.conversation.placement import Placement, ProposedReuse
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness, choice, texts

ONCE = Path(__file__).parent / "fixtures" / "once_graphs"
NUMBER = "123456"
OFFER = "Is it all right to use it here?"
LOOK_UP = "Which number shall I look up?"
ANOTHER = "Type another number."


@pytest.fixture
async def chat(frozen_clock: FrozenClock, seeded_ids: IdGenerator) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=ONCE) as harness:
        yield harness


def value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


async def _offered_at_the_lookup(chat: ChatHarness) -> str:
    """The customer gave the number to one workflow, then starts the lookup: its first
    called graph offers the number. Returns the payload of the offer's reply buttons."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_FIRST"))
    await chat.say(NUMBER, reading=value(NUMBER))
    wanted = Reading(requests=[Request(intent="TOY_LOOKUP", when=When.NOW, confidence=0.95)])
    reply = await chat.say("look it up", reading=wanted)
    shown = texts(reply.messages)
    assert OFFER in shown
    assert LOOK_UP not in shown
    return shown


async def test_a_number_kept_in_a_called_graph_is_not_offered_where_another_is_asked(
    chat: ChatHarness,
) -> None:
    await _offered_at_the_lookup(chat)
    offer = (await chat.delivered())[-1]
    kept = await chat.say(button=choice([offer], "Yes"))
    shown = texts(kept.messages)
    assert ANOTHER in shown
    assert OFFER not in shown


async def test_a_number_declined_at_one_question_is_not_offered_at_the_next(
    chat: ChatHarness,
) -> None:
    await _offered_at_the_lookup(chat)
    offer = (await chat.delivered())[-1]
    declined = await chat.say(button=choice([offer], "No"))
    assert LOOK_UP in texts(declined.messages)
    typed = await chat.say("654321", reading=value("654321"))
    shown = texts(typed.messages)
    assert ANOTHER in shown
    assert OFFER not in shown


CODE = "Your code?"


@pytest.mark.parametrize(("typed", "offered"), [(NUMBER, False), ("654321", True)])
async def test_a_number_the_run_itself_took_is_not_offered_in_a_called_graph(
    chat: ChatHarness, typed: str, offered: bool
) -> None:
    """The root asks for a code under its own name and form (nothing is offered there). Once
    the root holds the number given earlier, the called graph that asks for another one asks
    plainly; with a different code in the root, the earlier number is offered there."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_FIRST"))
    await chat.say(NUMBER, reading=value(NUMBER))
    wanted = Reading(requests=[Request(intent="TOY_KEEP", when=When.NOW, confidence=0.95)])
    started = await chat.say("keep it", reading=wanted)
    assert CODE in texts(started.messages)
    assert OFFER not in texts(started.messages)
    reply = await chat.say(typed, reading=value(typed))
    shown = texts(reply.messages)
    assert (OFFER in shown) is offered
    assert (ANOTHER in shown) is not offered


@pytest.mark.parametrize("tapped", [False, True])
async def test_the_number_is_offered_when_no_model_answers_the_placement(
    chat: ChatHarness, tapped: bool
) -> None:
    """The offer comes from the questions' own declarations: a placement reading that
    timed out (typed start) or was never needed (tapped start) changes nothing."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_FIRST"))
    await chat.say(NUMBER, reading=value(NUMBER))
    chat.placer.placements.append(None)
    if tapped:
        reply = await chat.say(button=intent_payload("TOY_LOOKUP"))
    else:
        wanted = Reading(requests=[Request(intent="TOY_LOOKUP", when=When.NOW, confidence=0.95)])
        reply = await chat.say("look it up", reading=wanted)
    shown = texts(reply.messages)
    assert OFFER in shown
    assert LOOK_UP not in shown


async def test_a_reply_pointing_to_the_number_the_run_took_is_offered_it(
    chat: ChatHarness,
) -> None:
    """The number was kept in the first called graph, so the next one asks plainly. The
    customer then points to it ("use the earlier one"): that is their request, so it is
    offered, and a Yes takes it."""
    await _offered_at_the_lookup(chat)
    offer = (await chat.delivered())[-1]
    asked = await chat.say(button=choice([offer], "Yes"))
    assert ANOTHER in texts(asked.messages)
    pointed = Placement(
        reuse=[
            ProposedReuse(
                question="toy_other/ask_other", given="g1", same=True, quote="the earlier one"
            )
        ]
    )
    chat.placer.placements.extend([pointed, pointed])
    reply = await chat.say("use the earlier one", reading=value("use the earlier one"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "placement.given"
    shown = texts(reply.messages)
    assert OFFER in shown
    assert ANOTHER not in shown
    kept = await chat.say(button=choice(reply.messages, "Yes"))
    assert OFFER not in texts(kept.messages)
    assert ANOTHER not in texts(kept.messages)


@pytest.mark.parametrize("kept", [True, False])
async def test_a_start_that_points_to_the_number_still_offers_it_once(
    chat: ChatHarness, kept: bool
) -> None:
    """The message that starts the lookup points to the number, and the reading proposes it
    for both questions with those words. It is offered at the first one; the second asks
    for another number plainly, whether the offer was kept or declined."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_FIRST"))
    await chat.say(NUMBER, reading=value(NUMBER))
    pointed = [
        ProposedReuse(question=key, given="g1", same=True, quote="the earlier one")
        for key in ("toy_find/ask_number", "toy_other/ask_other")
    ]
    chat.placer.placements.append(Placement(reuse=pointed))
    wanted = Reading(requests=[Request(intent="TOY_LOOKUP", when=When.NOW, confidence=0.95)])
    offered = await chat.say("look it up with the earlier one", reading=wanted)
    assert OFFER in texts(offered.messages)
    if kept:
        reply = await chat.say(button=choice(offered.messages, "Yes"))
    else:
        await chat.say(button=choice(offered.messages, "No"))
        reply = await chat.say("654321", reading=value("654321"))
    shown = texts(reply.messages)
    assert ANOTHER in shown
    assert OFFER not in shown
