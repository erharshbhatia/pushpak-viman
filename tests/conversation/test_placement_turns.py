"""The placement reading end to end, on memory and Postgres: a workflow
started from typed text skips a later question the message already answered and says so;
anything code cannot check is dropped and the question is asked as today; with the switch
off nothing changes."""

from engine.conversation.payloads import intent_payload
from engine.conversation.placement import Placement, ProposedAnswer
from engine.conversation.reading import Reading, Request
from tests.conversation.harness import ChatHarness, texts

PAY = Reading(requests=[Request(intent="TOY_PAY", confidence=0.9)])
METHOD = "toy_pay/pick_method"


def card(quote: str = "by card") -> Placement:
    return Placement(answers=[ProposedAnswer(question=METHOD, value="CARD", quote=quote)])


async def test_a_start_skips_the_answered_question_without_saying_it(
    placing: ChatHarness,
) -> None:
    await placing.start()
    placing.placer.placements.append(card())
    reply = await placing.say("I want to pay by card", reading=PAY)
    said = texts(reply.messages)
    assert "Using:" not in said  # recorded, never said
    assert "Pay with CARD?" in said
    assert "How would you like to pay?" not in said
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert [a.key for a in reply.understanding.placement.answers] == [METHOD]
    request = placing.placer.requests[0]
    assert [q.key for q in request.map.questions] == [METHOD]
    assert request.timeout_s == 8.0  # the start limit


async def test_a_quote_not_in_the_message_is_dropped_and_the_question_asked(
    placing: ChatHarness,
) -> None:
    await placing.start()
    placing.placer.placements.append(card(quote="with my card please"))
    reply = await placing.say("I want to pay by card", reading=PAY)
    assert "How would you like to pay?" in texts(reply.messages)
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert reply.understanding.placement.dropped == [f"{METHOD}:quote"]


async def test_no_answer_in_time_behaves_as_today(placing: ChatHarness) -> None:
    await placing.start()
    placing.placer.placements.append(None)
    reply = await placing.say("I want to pay by card", reading=PAY)
    assert "How would you like to pay?" in texts(reply.messages)
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert reply.understanding.placement.failure == "TIMEOUT"


async def test_a_button_start_does_not_place(placing: ChatHarness) -> None:
    await placing.start()
    reply = await placing.say(button=intent_payload("TOY_PAY"))
    assert "How would you like to pay?" in texts(reply.messages)
    assert not placing.placer.requests


async def test_typed_text_that_does_not_answer_places_but_never_the_question_on_screen(
    placing: ChatHarness,
) -> None:
    await placing.start()
    await placing.say(button=intent_payload("TOY_PAY"))
    placing.placer.placements.append(card(quote="card"))
    reply = await placing.say("hmm card maybe", reading=Reading())
    assert reply.understanding is not None
    placement = reply.understanding.placement
    assert placement is not None
    assert placement.trigger == "unfit"
    assert placing.placer.requests[-1].timeout_s == 8.0
    assert placement.dropped == [f"{METHOD}:pending"]
    assert reply.understanding.rule == "unclear"  # the plan is today's
