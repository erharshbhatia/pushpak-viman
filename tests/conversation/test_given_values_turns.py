"""Values the customer gave earlier are offered to the next workflow, end
to end on memory and Postgres: always keep-or-change with a masked label; keep skips the
question, change and a value the question refuses ask it plainly; another account confirmed
in between gets nothing; tapped starts and switches are offered too."""

from datetime import timedelta
from uuid import UUID

from engine.conversation.lines import LineKind
from engine.conversation.payloads import intent_payload
from engine.conversation.placement import Placement, ProposedAnswer, ProposedReuse
from engine.conversation.reading import Another, Answer, AnswerKind, Reading, Request, When
from engine.conversation.understanding import TurnUnderstanding
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from tests.conversation.given_chat import given_chat, visiting
from tests.conversation.harness import ChatHarness, choice, texts
from tests.conversation.test_acknowledgement_turns import ScriptedLines

__all__ = ["visiting"]

APP_REF = "toy_visit/ask_app_ref"
PURPOSE = "toy_visit/ask_purpose"
REFERENCE = "07/52384/26"
OFFER = "Earlier you told me ••••4/26. Is it all right to use it here?"


def value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


def wants(intent: str, when: When = When.AFTER) -> Reading:
    return Reading(requests=[Request(intent=intent, when=when, confidence=0.9)])


async def give_reference(chat: ChatHarness) -> None:
    """The customer finishes Toy reference: a reference, a ticket number, a long note (not a
    value) and a code (never remembered)."""
    await chat.say(button=intent_payload("TOY_REF"))
    for said in (REFERENCE, "D-55", "please call me back after five", "123456"):
        await chat.say(said, reading=value(said))


def visit_for_this_connection(given: str) -> Placement:
    return Placement(
        request="I want to visit",
        answers=[ProposedAnswer(question=PURPOSE, value="APPLICATION", quote="this application")],
        reuse=[ProposedReuse(question=APP_REF, given=given, same=True, quote="this application")],
    )


def placement_of(understanding: TurnUnderstanding | None) -> list[str]:
    assert understanding is not None
    assert understanding.placement is not None
    return [f"{a.key}:{a.origin}" for a in understanding.placement.answers]


async def test_a_reference_given_earlier_is_offered_and_keep_skips_the_question(
    visiting: ChatHarness,
) -> None:
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g2"))
    reply = await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    request = visiting.placer.requests[-1]
    assert [(g.id, g.source) for g in request.given] == [
        ("g1", "toy_ref/ask_plain"),
        ("g2", "toy_ref/ask_ref"),
    ]
    assert placement_of(reply.understanding) == [f"{PURPOSE}:message", f"{APP_REF}:given"]
    shown = texts(reply.messages)
    assert OFFER in shown
    assert REFERENCE not in shown
    kept = await visiting.say(button=choice(reply.messages, "Yes"))
    assert "The visitor desk is open 10 to 5." in texts(kept.messages)
    assert "Type the application reference." not in texts(kept.messages)


async def test_change_asks_the_question_plainly(visiting: ChatHarness) -> None:
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g2"))
    reply = await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    changed = await visiting.say(button=choice(reply.messages, "No"))
    assert "Type the application reference." in texts(changed.messages)


def confirm(said: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.CONFIRM, value=said, whole_message=True, confidence=0.95)
    )


async def test_a_typed_yes_in_any_words_keeps_the_offered_value(visiting: ChatHarness) -> None:
    """The offer asks "Shall I use it here?": a yes typed in any language (read as a
    confirmation) answers it as the tap does, and is never a reply that does not fit."""
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g2"))
    await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    kept = await visiting.say("haan ji", reading=confirm("yes"))
    assert kept.understanding is not None
    assert kept.understanding.rule == "answer"
    assert "The visitor desk is open 10 to 5." in texts(kept.messages)
    assert OFFER not in texts(kept.messages)


async def test_a_typed_no_asks_the_question_plainly(visiting: ChatHarness) -> None:
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g2"))
    await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    changed = await visiting.say("na", reading=confirm("no"))
    assert "Type the application reference." in texts(changed.messages)


async def test_a_typed_yes_matching_the_button_label_keeps_it(visiting: ChatHarness) -> None:
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g2"))
    await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    kept = await visiting.say("yes")
    assert "The visitor desk is open 10 to 5." in texts(kept.messages)


async def test_a_given_value_the_question_refuses_is_never_offered(
    visiting: ChatHarness,
) -> None:
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(visit_for_this_connection("g1"))
    reply = await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    shown = texts(reply.messages)
    assert "Type the application reference." in shown
    assert "earlier" not in shown


async def test_another_account_confirmed_since_gets_nothing(visiting: ChatHarness) -> None:
    started = await visiting.start()
    await give_reference(visiting)
    await visiting.advance(timedelta(seconds=5))
    async with visiting.uow_factory() as uow:
        await uow.conversation_states.confirm_customer(
            ConversationId(started.conversation_id), "acct:other", now=visiting.clock.now()
        )
        await uow.commit()
    await visiting.say("I want to visit for this application", reading=wants("TOY_VISIT"))
    assert visiting.placer.requests[-1].given == ()


async def test_a_tapped_start_is_offered_given_values_with_no_message(
    visiting: ChatHarness,
) -> None:
    """Taps too (one model call, only when a value fits)."""
    await visiting.start()
    await give_reference(visiting)
    visiting.placer.placements.append(
        Placement(reuse=[ProposedReuse(question=APP_REF, given="g2", same=True)])
    )
    reply = await visiting.say(button=intent_payload("TOY_VISIT"))
    request = visiting.placer.requests[-1]
    assert request.text == ""
    assert APP_REF in [q.key for q in request.map.questions]  # only questions a value fits
    assert PURPOSE not in [q.key for q in request.map.questions]
    assert placement_of(reply.understanding) == [f"{APP_REF}:given"]
    asked = await visiting.say(button=choice(reply.messages, "Escalate an application"))
    assert OFFER in texts(asked.messages)


async def test_a_switch_offers_a_value_from_the_paused_run(visiting: ChatHarness) -> None:
    """Pausing a task never forgets what the customer gave."""
    await visiting.start()
    await visiting.say(button=intent_payload("TOY_REF"))
    await visiting.say(REFERENCE, reading=value(REFERENCE))
    visiting.placer.placements.append(visit_for_this_connection("g1"))
    reply = await visiting.say(
        "I want to visit for this application now", reading=wants("TOY_VISIT", When.NOW)
    )
    assert [(g.id, g.source) for g in visiting.placer.requests[-1].given] == [
        ("g1", "toy_ref/ask_ref")
    ]
    assert OFFER in texts(reply.messages)


async def test_a_value_given_earlier_is_never_in_the_acknowledgement(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A value from earlier in the chat is offered next ("You gave …
    earlier. Shall I use it here?"), so the acknowledgement must not already say it is being
    used; only what this message said is understood."""
    lines = ScriptedLines()
    async with given_chat(frozen_clock, seeded_ids, line_phraser=lines) as chat:
        await chat.start()
        await give_reference(chat)
        chat.placer.placements.append(visit_for_this_connection("g2"))
        reply = await chat.say("I want to visit for this application", reading=wants("TOY_VISIT"))
        assert placement_of(reply.understanding) == [f"{PURPOSE}:message", f"{APP_REF}:given"]
        (start,) = [a for a in lines.requests[-1].lines if a.kind is LineKind.START]
        assert start.understood
        assert not [u for u in start.understood if u.endswith("9/11")]
        assert OFFER in texts(reply.messages)


async def _active_objective(chat: ChatHarness, conversation_id: UUID) -> str:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(conversation_id))
    assert record is not None
    assert record.state.objectives.active is not None
    return record.state.objectives.active.hex


async def test_another_one_is_never_offered_what_it_replaces(visiting: ChatHarness) -> None:
    """ "another one" ends the active request because the customer wants a
    different thing of the same kind; the values given to it are what they moved away from,
    so they are never offered to the new request. A value from another request still is."""
    await visiting.start()
    await give_reference(visiting)
    started = await visiting.say(button=intent_payload("TOY_REF"))
    await visiting.say("02/22222/22", reading=value("02/22222/22"))
    objective = await _active_objective(visiting, started.conversation_id)
    replaced = await visiting.say(
        "another reference",
        reading=Reading(
            requests=[
                Request(
                    intent="TOY_REF",
                    when=When.NOW,
                    confidence=0.95,
                    another=Another(objective=objective, quote="another reference"),
                )
            ]
        ),
    )
    assert replaced.understanding is not None
    assert replaced.understanding.rule == "request.another"
    offered = [g.value for g in visiting.placer.requests[-1].given]
    assert "02/22222/22" not in offered
    assert REFERENCE in offered
