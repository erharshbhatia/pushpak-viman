"""Values given earlier are offered on every start and every return, end to end on memory and
Postgres: a queued request started on a yes to "next up", a paused run resumed at its question, and a reply that does not fit the pending question
but points to the value given earlier all get the keep-or-change question instead of the
question asked again."""

from datetime import timedelta

from engine.conversation.manager import TurnReply
from engine.conversation.payloads import intent_payload
from engine.conversation.placement import Placement, ProposedReuse
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.conversation.understanding import TurnUnderstanding
from tests.conversation.given_chat import visiting
from tests.conversation.harness import ChatHarness, choice, texts

__all__ = ["visiting"]

STATUS_REF = "toy_status/ask_status_ref"
REFERENCE = "07/52384/26"
OFFER = "Earlier you told me ••••4/26. Is it all right to use it here?"
STATUS_QUESTION = "Which application reference should I check?"
APPROVED = "That application is approved."


def value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


def confirm(said: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.CONFIRM, value=said, whole_message=True, confidence=0.95)
    )


def wants(*intents: tuple[str, When]) -> Reading:
    return Reading(
        requests=[Request(intent=intent, when=when, confidence=0.9) for intent, when in intents]
    )


def reuse(quote: str = "") -> Placement:
    """The reading judges the reference given at Toy reference (`g2`: the ticket number given
    after it is `g1`) the same thing the status question asks for."""
    return Placement(reuse=[ProposedReuse(question=STATUS_REF, given="g2", same=True, quote=quote)])


async def answer_reference(chat: ChatHarness) -> TurnReply:
    """Toy reference's questions answered: a reference, a ticket number, a long note (not a
    value) and a code (never remembered). Returns the last reply."""
    reply = None
    for said in (REFERENCE, "D-55", "please call me back after five", "123456"):
        reply = await chat.say(said, reading=value(said))
    assert reply is not None
    return reply


def given_answers(understanding: TurnUnderstanding | None) -> list[str]:
    assert understanding is not None
    assert understanding.placement is not None
    return [f"{a.key}:{a.origin}" for a in understanding.placement.answers]


async def two_requests(chat: ChatHarness) -> TurnReply:
    """One message, three requests: Toy reference now, then a visit (it takes the background
    lane) and Toy status (queued). Toy reference is answered to its end, the
    visit comes forward and is answered, and the queued request is offered."""
    await chat.start()
    await chat.say(
        "show my reference, then a visit, and then the status of my application",
        reading=wants(("TOY_REF", When.NOW), ("TOY_VISIT", When.AFTER), ("TOY_STATUS", When.AFTER)),
    )
    handed = await answer_reference(chat)
    assert texts(handed.messages).endswith("Why do you want to visit?")
    ended = await chat.say(
        button=choice(handed.messages, "Meet the hardware team"), reading=Reading()
    )
    assert choice(ended.messages, "Yes")
    return ended


async def test_a_held_question_brought_forward_is_offered_the_value(
    visiting: ChatHarness,
) -> None:
    """Toy status waits in the background, its question held; when Toy
    reference ends, Toy status comes forward with no "shall we?" and its held question offers
    the reference given in front, keep-or-change, instead of asking again."""
    await visiting.start()
    started = await visiting.say(
        "show my reference and then the status of my application",
        reading=wants(("TOY_REF", When.NOW), ("TOY_STATUS", When.AFTER)),
    )
    assert STATUS_QUESTION not in texts(started.messages)  # held
    said = (REFERENCE, "D-55", "please call me back after five")
    for text in said:
        await visiting.say(text, reading=value(text))
    visiting.placer.placements.append(reuse())
    handed = await visiting.say("123456", reading=value("123456"))
    shown = texts(handed.messages)
    assert "move on to your other request" in shown
    assert OFFER in shown
    assert STATUS_QUESTION not in shown
    assert shown.endswith(OFFER) or choice(handed.messages, "Yes")
    assert visiting.placer.requests[-1].text == ""
    assert [q.key for q in visiting.placer.requests[-1].map.questions] == [STATUS_REF]
    kept = await visiting.say(button=choice(handed.messages, "Yes"))
    assert APPROVED in texts(kept.messages)


async def test_a_held_menu_is_asked_again_and_a_later_question_is_offered_the_value(
    visiting: ChatHarness,
) -> None:
    """The visit started in the background before the reference was
    given; brought forward, its held menu is asked again as it was (a fixed choice is never
    offered a value), and the reference is kept for the later question it fits, which offers
    it keep-or-change when the customer gets there."""
    await visiting.start()
    await visiting.say(
        "show my reference and then a visit",
        reading=wants(("TOY_REF", When.NOW), ("TOY_VISIT", When.AFTER)),
    )
    app_ref = "toy_visit/ask_app_ref"
    visiting.placer.placements.append(
        Placement(reuse=[ProposedReuse(question=app_ref, given="g2", same=True)])
    )
    handed = await answer_reference(visiting)
    assert texts(handed.messages).endswith("Why do you want to visit?")
    request = visiting.placer.requests[-1]
    sent = [q.key for q in request.map.questions]
    assert app_ref in sent
    assert "toy_visit/ask_purpose" not in sent  # the menu on screen is not sent
    later = await visiting.say(button=choice(handed.messages, "Escalate an application"))
    shown = texts(later.messages)
    assert OFFER in shown
    assert "Type the application reference." not in shown


async def test_a_queued_request_started_on_a_tapped_yes_is_offered_the_value(
    visiting: ChatHarness,
) -> None:
    """A yes to "next up" carries no request text: the given value is still offered at the
    queued workflow's first question it fits (`StartObjective`)."""
    ended = await two_requests(visiting)
    visiting.placer.placements.append(reuse())
    started = await visiting.say(button=choice(ended.messages, "Yes"))
    assert started.understanding is not None
    assert started.understanding.act == "StartObjective"
    request = visiting.placer.requests[-1]
    assert request.text == ""
    assert [q.key for q in request.map.questions] == [STATUS_REF]
    assert given_answers(started.understanding) == [f"{STATUS_REF}:given"]
    shown = texts(started.messages)
    assert OFFER in shown
    assert STATUS_QUESTION not in shown
    assert REFERENCE not in shown
    kept = await visiting.say(button=choice(started.messages, "Yes"))
    assert APPROVED in texts(kept.messages)


async def test_a_queued_request_started_on_a_typed_yes_is_offered_the_value(
    visiting: ChatHarness,
) -> None:
    await two_requests(visiting)
    visiting.placer.placements.append(reuse())
    started = await visiting.say("sure, go ahead", reading=confirm("yes"))
    assert started.understanding is not None
    assert started.understanding.act == "StartObjective"
    assert given_answers(started.understanding) == [f"{STATUS_REF}:given"]
    assert OFFER in texts(started.messages)
    changed = await visiting.say(button=choice(started.messages, "No"))
    assert STATUS_QUESTION in texts(changed.messages)


async def test_a_paused_run_resumed_at_its_question_is_offered_the_value(
    visiting: ChatHarness,
) -> None:
    """Toy status waits at its question; the customer switches to Toy reference "now" and
    gives the reference there; going back to Toy status offers it instead of asking again."""
    await visiting.start()
    asked = await visiting.say(button=intent_payload("TOY_STATUS"))
    assert STATUS_QUESTION in texts(asked.messages)
    await visiting.say("show my reference first", reading=wants(("TOY_REF", When.NOW)))
    ended = await answer_reference(visiting)
    visiting.placer.placements.append(reuse())
    back = await visiting.say(button=choice(ended.messages, "Yes"))
    assert back.understanding is not None
    assert back.understanding.act == "Resume"
    assert visiting.placer.requests[-1].pending is None
    assert given_answers(back.understanding) == [f"{STATUS_REF}:given"]
    shown = texts(back.messages)
    assert OFFER in shown
    assert STATUS_QUESTION not in shown
    kept = await visiting.say(button=choice(back.messages, "Yes"))
    assert APPROVED in texts(kept.messages)


async def test_a_paused_run_resumed_with_no_fitting_value_asks_its_question(
    visiting: ChatHarness,
) -> None:
    await visiting.start()
    await visiting.say(button=intent_payload("TOY_STATUS"))
    await visiting.say("show my reference first", reading=wants(("TOY_REF", When.NOW)))
    ended = await answer_reference(visiting)
    calls = len(visiting.placer.requests)
    visiting.placer.placements.append(Placement())
    back = await visiting.say(button=choice(ended.messages, "Yes"))
    assert len(visiting.placer.requests) == calls + 1
    shown = texts(back.messages)
    assert STATUS_QUESTION in shown
    assert OFFER not in shown


async def _at_status_question(chat: ChatHarness) -> None:
    """The reference given at Toy reference; Toy status started by a tap whose offer the
    reading did not judge the same, so its question is asked plainly."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_REF"))
    await answer_reference(chat)
    chat.placer.placements.append(Placement())
    asked = await chat.say(button=intent_payload("TOY_STATUS"))
    assert STATUS_QUESTION in texts(asked.messages)


async def test_a_reply_pointing_to_the_earlier_value_is_offered_it(
    visiting: ChatHarness,
) -> None:
    """ "Use the earlier one" at a question with a declared form does not fit it: it is
    never stored or refused as the value; the value it points to is offered keep-or-change."""
    await _at_status_question(visiting)
    # The placement call for the unfit reply and the offer at the question run together.
    visiting.placer.placements.extend([reuse("the earlier one"), reuse("the earlier one")])
    reply = await visiting.say("use the earlier one", reading=value("use the earlier one"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "placement.given"
    assert given_answers(reply.understanding) == [f"{STATUS_REF}:given"]
    shown = texts(reply.messages)
    assert OFFER in shown
    assert STATUS_QUESTION not in shown
    kept = await visiting.say(button=choice(reply.messages, "Yes"))
    assert APPROVED in texts(kept.messages)


async def test_a_reply_pointing_to_the_earlier_value_keeps_the_language_it_asks_for(
    visiting: ChatHarness,
) -> None:
    """The plan is rebuilt for the offer; the language the same message asked for
    (beside a request for later) is still accepted and said first."""
    await _at_status_question(visiting)
    # Three placement calls run together, in no fixed order: the unfit reply, the offer at
    # the question, and the request kept for later (it has no such question: dropped).
    visiting.placer.placements.extend([reuse("the earlier one") for _ in range(3)])
    said = "use the earlier one, show my reference after, and talk in Hindi"
    reading = Reading(
        requested_language="hi",
        answer=Answer(
            kind=AnswerKind.VALUE,
            value="use the earlier one",
            whole_message=False,
            confidence=0.95,
            quote="use the earlier one",
        ),
        requests=[Request(intent="TOY_REF", when=When.AFTER, when_quote="after", confidence=0.9)],
    )
    reply = await visiting.say(said, reading=reading)
    assert reply.understanding is not None
    assert reply.understanding.rule == "placement.given"
    assert reply.messages[0].reply_language == "hi"
    assert OFFER in texts(reply.messages)


async def _offer_declined(chat: ChatHarness) -> None:
    """The reference given at Toy reference, offered at Toy status and declined there: the
    status question is asked plainly."""
    await chat.start()
    await chat.say(button=intent_payload("TOY_REF"))
    await answer_reference(chat)
    chat.placer.placements.append(reuse())
    offered = await chat.say(button=intent_payload("TOY_STATUS"))
    assert OFFER in texts(offered.messages)
    declined = await chat.say(button=choice(offered.messages, "No"))
    assert STATUS_QUESTION in texts(declined.messages)


async def test_a_reply_pointing_to_a_value_declined_before_is_offered_it_again(
    visiting: ChatHarness,
) -> None:
    """A value is offered once in a run unless the customer points to it. "Use the
    earlier one" after a No brings the offer back, and a Yes to it keeps the value."""
    await _offer_declined(visiting)
    visiting.placer.placements.extend([reuse("the earlier one"), reuse("the earlier one")])
    reply = await visiting.say("use the earlier one", reading=value("use the earlier one"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "placement.given"
    shown = texts(reply.messages)
    assert OFFER in shown
    assert STATUS_QUESTION not in shown
    kept = await visiting.say(button=choice(reply.messages, "Yes"))
    assert APPROVED in texts(kept.messages)


async def test_a_newer_value_is_offered_where_the_older_one_was_declined(
    visiting: ChatHarness,
) -> None:
    """The declined offer was about the first reference. A newer one given to
    another workflow since was never offered here: resuming at the question offers it."""
    await _offer_declined(visiting)
    await visiting.advance(timedelta(seconds=5))
    await visiting.say("show my reference first", reading=wants(("TOY_REF", When.NOW)))
    ended = None
    for said in ("02/22222/22", "D-66", "call me tomorrow please ok", "654321"):
        ended = await visiting.say(said, reading=value(said))
    assert ended is not None
    # Newest first: `g1` is the second ticket number, `g2` the second reference.
    newer = ProposedReuse(question=STATUS_REF, given="g2", same=True, quote="")
    visiting.placer.placements.append(Placement(reuse=[newer]))
    back = await visiting.say(button=choice(ended.messages, "Yes"))
    shown = texts(back.messages)
    assert "Earlier you told me ••••2/22. Is it all right to use it here?" in shown
    assert STATUS_QUESTION not in shown


async def test_a_reply_that_does_not_point_to_a_value_is_asked_again(
    visiting: ChatHarness,
) -> None:
    await _at_status_question(visiting)
    visiting.placer.placements.extend([reuse(), reuse()])
    reply = await visiting.say("what is that for", reading=value("what is that for"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "answer.unfit"
    shown = texts(reply.messages)
    assert STATUS_QUESTION in shown
    assert OFFER not in shown
