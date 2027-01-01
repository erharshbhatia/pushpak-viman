"""The request is never offered back as an answer, end to end: the words
that started the workflow are not offered for its free-text question after the customer
picks "another reason", and the question is asked plainly; a detail outside the request is
offered keep-or-change."""

from engine.conversation.placement import Placement, ProposedAnswer
from engine.conversation.reading import Reading, Request
from tests.conversation.given_chat import visiting
from tests.conversation.harness import ChatHarness, choice, texts

__all__ = ["visiting"]

VISIT = Reading(requests=[Request(intent="TOY_VISIT", confidence=0.9)])
REASON = "toy_visit/ask_reason"


async def test_the_request_is_not_offered_as_the_reason(visiting: ChatHarness) -> None:
    await visiting.start()
    said = "I want to visit the data centre"
    visiting.placer.placements.append(
        Placement(request=said, answers=[ProposedAnswer(question=REASON, value=said, quote=said)])
    )
    reply = await visiting.say(said, reading=VISIT)
    assert reply.understanding is not None
    assert reply.understanding.placement is not None
    assert reply.understanding.placement.dropped == [f"{REASON}:request_words"]
    asked = await visiting.say(button=choice(reply.messages, "Another reason"))
    shown = texts(asked.messages)
    assert "Tell us in your words why you want to visit." in shown
    assert "I noticed you said" not in shown
    assert "didn't get that" not in shown


async def test_a_detail_outside_the_request_is_offered(visiting: ChatHarness) -> None:
    await visiting.start()
    said = "I want to visit the data centre because the front desk ignored me"
    detail = "the front desk ignored me"
    visiting.placer.placements.append(
        Placement(
            request="I want to visit the data centre",
            answers=[ProposedAnswer(question=REASON, value=detail, quote=detail)],
        )
    )
    reply = await visiting.say(said, reading=VISIT)
    asked = await visiting.say(button=choice(reply.messages, "Another reason"))
    shown = texts(asked.messages)
    assert f'"{detail}"' in shown
    assert "I want to visit" not in shown
