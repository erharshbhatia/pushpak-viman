"""The customer changes an earlier answer of the request in progress
("I'd rather not get on a call" at the account question): the run moves back to that menu
with the new answer, the question that follows is asked afresh with its first wording (never
the retry wording), the change is acknowledged before it, and saying it again works again."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from engine.conversation.lines import LineKind
from engine.conversation.payloads import intent_payload
from engine.conversation.placement import Placement, ProposedAnswer
from engine.conversation.reading import Reading, Request
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness, choice, texts
from tests.conversation.test_acknowledgement_turns import ScriptedLines

JUMPS = Path(__file__).parent / "fixtures" / "jump_graphs"
REFUSAL = "i'd rather not get on a call"
ASK = "Type your account number."
RETRY = "That doesn't look right. Type the 8-digit account number."
MENU = "Top up in the console, or on a call?"
WORDED = "Sure, paying online works."


@pytest.fixture
def lines() -> ScriptedLines:
    return ScriptedLines(text=WORDED)


@pytest.fixture
async def chat(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, lines: ScriptedLines
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(
        frozen_clock, seeded_ids, graphs_dir=JUMPS, line_phraser=lines
    ) as harness:
        yield harness


def online() -> Placement:
    return Placement(
        answers=[
            ProposedAnswer(
                question="toy_where/ask_how", value="CONSOLE", quote="rather not get on a call"
            )
        ]
    )


async def at_the_account_question(chat: ChatHarness) -> None:
    await chat.start()
    menu = await chat.say(button=intent_payload("TOY_WHERE"))
    assert MENU in texts(menu.messages)
    asked = await chat.say(button=choice(menu.messages, "Top up on a call"))
    assert texts(asked.messages).endswith(ASK)


async def test_a_changed_answer_asks_the_next_question_afresh_and_is_acknowledged(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await at_the_account_question(chat)
    chat.placer.placements.append(online())
    moved = await chat.say(REFUSAL, reading=Reading())
    assert moved.understanding is not None
    assert moved.understanding.rule == "placement.jump"
    shown = texts(moved.messages)
    assert RETRY not in shown
    assert MENU not in shown
    assert shown.endswith(ASK)
    assert shown.index(WORDED) < shown.index(ASK)
    (changed,) = [line for r in lines.requests for line in r.lines]
    assert changed.kind is LineKind.CHANGED
    assert changed.understood == ("Top up in the console",)
    assert changed.goal is not None


async def test_saying_it_again_moves_back_again_without_asking_the_menu(
    chat: ChatHarness,
) -> None:
    await at_the_account_question(chat)
    chat.placer.placements.append(online())
    await chat.say(REFUSAL, reading=Reading())
    chat.placer.placements.append(online())
    again = await chat.say(REFUSAL, reading=Reading())
    shown = texts(again.messages)
    assert MENU not in shown
    assert RETRY not in shown
    assert shown.endswith(ASK)


async def test_a_language_asked_for_beside_the_changed_answer_is_accepted_as_well(
    chat: ChatHarness,
) -> None:
    """The move back to the menu keeps the language the same message asked for."""
    await at_the_account_question(chat)
    chat.placer.placements.append(online())
    asked = Reading(requested_language="en", requests=[Request(intent="TOY_WHERE", confidence=0.9)])
    moved = await chat.say(f"talk in English. {REFUSAL}", reading=asked)
    assert moved.understanding is not None
    assert moved.understanding.rule == "placement.jump"
    assert moved.messages[0].text.endswith("From now on I'll reply in English.")
    assert moved.messages[0].reply_language == "en"
    assert texts(moved.messages).endswith(ASK)
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(moved.conversation_id))
    assert record is not None
    assert record.state.reply_language == "en"
