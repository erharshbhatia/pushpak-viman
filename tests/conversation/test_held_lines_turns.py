"""Held lines, end to end through `HandleTurn` and the
runtime's timers: what the background request's run says on a timer wake (a timeout or an
expiry line) never appears mid front flow; it is said, word for word and once, when the front
request ends, on a turn or on the wake that ends it. A held question the customer never saw
that expires, from a run that did nothing else, is never closed out loud: the request starts
again when it comes to the front (asked about first when the front ends on a wake). And when
the front request ends on a wake, the listener's hand-over keeps the values given earlier for
the request brought forward."""

import shutil
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.conversation.placement import Placement, ProposedReuse
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, ConversationState
from engine.domain.ids import IdGenerator
from engine.domain.placement import placed_answers
from engine.domain.traversal import TraversalStatus
from tests.conversation.harness import GRAPHS, ChatHarness, chat_harness, choice, texts
from tests.persistence.contracts.conftest import _truncate_engine_tables

HELD_GRAPHS = Path(__file__).parent / "fixtures" / "held_graphs"
GIVEN_GRAPHS = Path(__file__).parent / "fixtures" / "given_graphs"
PAY_QUESTION = "How would you like to pay?"
REMINDER = "Here is your reminder."
REMIND_CLOSED = "I closed the reminder as there was no reply."
SURVEY_QUESTION = "Shall I note your view?"
SURVEY_CLOSED = "I closed the survey as there was no reply."
HAND_OVER = "Let's move on to your other request."
LOOKUP_REF = "toy_lookup/ask_lookup_ref"
LOOKUP_QUESTION = "Which record reference should I look up?"
REFERENCE = "07/52384/26"
OFFER = "Earlier you told me ••••4/26. Is it all right to use it here?"


async def _harness(
    tmp_path: Path,
    clock: FrozenClock,
    ids: IdGenerator,
    *extra: Path,
    database_url: str | None = None,
) -> AsyncIterator[ChatHarness]:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    for source in (HELD_GRAPHS, *extra):
        shutil.copytree(source, graphs, dirs_exist_ok=True)
    async with chat_harness(clock, ids, graphs_dir=graphs, database_url=database_url) as harness:
        yield harness


@pytest.fixture
async def chat(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    async for harness in _harness(tmp_path, frozen_clock, seeded_ids):
        yield harness


@pytest.fixture(params=["memory", "postgres"])
async def given(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
) -> AsyncIterator[ChatHarness]:
    """On Postgres too: the listener keeps the placement inside the checkpoint's own
    transaction."""
    if request.param == "memory":
        async for harness in _harness(tmp_path, frozen_clock, seeded_ids, GIVEN_GRAPHS):
            yield harness
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        async for harness in _harness(
            tmp_path, frozen_clock, seeded_ids, GIVEN_GRAPHS, database_url=url
        ):
            yield harness
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()


def several(*intents: tuple[str, When]) -> Reading:
    return Reading(
        requests=[
            Request(intent=intent, when=when, when_quote="and then", confidence=0.9)
            for intent, when in intents
        ]
    )


def both(front: str, background: str) -> Reading:
    return several((front, When.NOW), (background, When.AFTER))


def value(text: str) -> Reading:
    return Reading(
        answer=Answer(kind=AnswerKind.VALUE, value=text, whole_message=True, confidence=0.95)
    )


async def state_of(chat: ChatHarness, conversation: UUID) -> ConversationState:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(conversation))
    assert record is not None
    return record.state


async def runs_of(chat: ChatHarness, objective: UUID | None) -> list[TraversalStatus]:
    assert objective is not None
    async with chat.uow_factory() as uow:
        runs = await uow.traversals.list_for_cases([CaseId(objective)], limit=10)
    return sorted((r.status for r in runs), key=lambda s: s.value)


# --- the front request ends on a turn ------------------------------------------------------


async def test_a_background_expiry_line_is_held_and_said_when_the_front_ends(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say("pay, then remind me", reading=both("TOY_PAY", "TOY_REMIND"))
    assert [m.text for m in started.messages][-2:] == [REMINDER, PAY_QUESTION]
    await chat.delivered()
    await chat.advance(timedelta(minutes=11))  # the held reminder question expires
    assert await chat.delivered() == []  # never mid front flow
    picked = await chat.say(button=choice(started.messages, "UPI"))
    assert REMIND_CLOSED not in texts(picked.messages)
    (line,) = (await state_of(chat, started.conversation_id)).held
    assert (line.kind, line.text) == (None, REMIND_CLOSED)
    ended = await chat.say("no")
    said = texts(ended.messages)
    assert REMIND_CLOSED in said  # word for word, when the front request ends
    assert REMINDER not in said  # sent once, at the start
    assert REMIND_CLOSED in texts(await chat.delivered())
    again = await chat.say("hello", reading=Reading(greets=True))
    assert REMIND_CLOSED not in texts(again.messages)  # said once
    assert (await state_of(chat, started.conversation_id)).held == ()


async def test_an_unseen_question_that_expired_starts_again_at_the_hand_over(
    chat: ChatHarness,
) -> None:
    """The survey asked first and said nothing; its held question expired unseen. Closing
    it out loud would be untrue (nothing was asked): it starts again when the front ends."""
    await chat.start()
    started = await chat.say("pay, then a survey", reading=both("TOY_PAY", "TOY_SURVEY"))
    assert SURVEY_QUESTION not in texts(started.messages)
    background = (await state_of(chat, started.conversation_id)).objectives.background
    await chat.delivered()
    await chat.advance(timedelta(minutes=11))
    assert await chat.delivered() == []
    picked = await chat.say(button=choice(started.messages, "UPI"))
    assert SURVEY_CLOSED not in texts(picked.messages)
    state = await state_of(chat, started.conversation_id)
    assert state.objectives.background == background  # kept to start again
    assert state.held == ()
    ended = await chat.say("no")
    said = texts(ended.messages)
    assert said.endswith(f"{HAND_OVER}\n{SURVEY_QUESTION}")
    assert SURVEY_CLOSED not in said
    assert await runs_of(chat, background) == [
        TraversalStatus.AWAITING_INPUT,
        TraversalStatus.COMPLETED,
    ]
    done = await chat.say("yes", reading=Reading())
    assert "Noted, thank you." in texts(done.messages)
    assert SURVEY_CLOSED not in texts(await chat.delivered())


# --- the front request ends on a wake (the listener) ---------------------------------------


async def test_a_held_expiry_line_is_sent_when_the_front_ends_on_a_timer(
    chat: ChatHarness,
) -> None:
    await chat.start()
    started = await chat.say("explain, then remind me", reading=both("TOY_EXPLAIN", "TOY_REMIND"))
    assert REMINDER in texts(started.messages)
    await chat.delivered()
    await chat.advance(timedelta(minutes=11))
    assert await chat.delivered() == []
    await chat.advance(timedelta(minutes=50))  # the front question expires, saying nothing
    assert [m.text for m in await chat.delivered()] == [REMIND_CLOSED]
    later = await chat.say("hello", reading=Reading(greets=True))
    assert REMIND_CLOSED not in texts(later.messages)
    assert REMIND_CLOSED not in texts(await chat.delivered())


async def test_an_unseen_expired_request_is_asked_about_when_the_front_ends_on_a_timer(
    chat: ChatHarness,
) -> None:
    """No run starts inside a wake: the request whose unseen question expired is asked about
    as next up, and started again on a yes."""
    await chat.start()
    await chat.say("explain, then a survey", reading=both("TOY_EXPLAIN", "TOY_SURVEY"))
    await chat.delivered()
    await chat.advance(timedelta(minutes=11))
    assert await chat.delivered() == []
    await chat.advance(timedelta(minutes=50))
    sent = await chat.delivered()
    assert SURVEY_CLOSED not in texts(sent)
    assert [c.label for m in sent for c in m.choices] == ["Yes", "No"]
    started = await chat.say(button=choice(sent, "Yes"))
    assert started.understanding is not None
    assert started.understanding.act == "StartObjective"
    assert SURVEY_QUESTION in texts(started.messages)


async def test_the_listener_hand_over_keeps_the_given_value_for_the_request_brought_forward(
    given: ChatHarness,
) -> None:
    """Toy reference ends on its expiry while Toy lookup waits in the background: the
    listener brings Toy lookup forward, places the reference given in front for its workflow
    (one call, no message) and keeps it on the objective; its held question is asked as held,
    and a reply pointing to the earlier value is offered it keep-or-change."""
    await given.start()
    started = await given.say(
        "show my reference, then look up my record", reading=both("TOY_REF", "TOY_LOOKUP")
    )
    background = (await state_of(given, started.conversation_id)).objectives.background
    assert background is not None
    for said in (REFERENCE, "D-55", "please call me back after five"):
        await given.say(said, reading=value(said))
    await given.delivered()
    given.placer.placements.append(
        Placement(reuse=[ProposedReuse(question=LOOKUP_REF, given="g2", same=True)])
    )
    await given.advance(timedelta(minutes=61))  # Toy reference's code question expires
    sent = [m.text for m in await given.delivered()]
    assert sent == [HAND_OVER, LOOKUP_QUESTION]
    request = given.placer.requests[-1]
    assert request.text == ""
    assert request.turn_id is None
    assert [q.key for q in request.map.questions] == [LOOKUP_REF]
    async with given.uow_factory() as uow:
        case = await uow.cases.get(CaseId(background))
    assert case is not None
    kept = placed_answers(case.details)[LOOKUP_REF]
    assert (kept.confirm, kept.turn) == (OFFER, None)
    given.placer.placements.extend(
        [
            Placement(reuse=[ProposedReuse(question=LOOKUP_REF, given="g2", same=True, quote=q)])
            for q in ("the earlier one", "the earlier one")
        ]
    )
    reply = await given.say("use the earlier one", reading=value("use the earlier one"))
    assert OFFER in texts(reply.messages)
    done = await given.say(button=choice(reply.messages, "Yes"))
    assert "That record is open." in texts(done.messages)
