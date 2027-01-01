"""Every conversation line about a request is worded about the
customer's goal when a model read the message (the configured plain line otherwise), and no
line names a workflow. A question keeps the words it was asked with when asked again."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Answer, AnswerKind, Reading, Request, When
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import REPO, ChatHarness, chat_harness, texts
from tests.conversation.test_acknowledgement_turns import ScriptedLines
from tests.conversation.test_handle_turn import _open_elsewhere

WORDED = "Of course, I'll keep that in mind for you."
REPEAT_WORDED = "I'm already sorting out your payment. Shall we carry on with it?"


@pytest.fixture
def lines() -> ScriptedLines:
    return ScriptedLines(text=WORDED)


@pytest.fixture
async def chat(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, lines: ScriptedLines
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids, line_phraser=lines) as harness:
        yield harness


def wants(intent: str, when: When, quote: str | None = None) -> Reading:
    """`quote`: the words that say when ("after" needs them in the message)."""
    return Reading(requests=[Request(intent=intent, when=when, when_quote=quote, confidence=0.9)])


def test_no_configured_line_names_a_workflow() -> None:
    """Fixed templates lose `{title}` (decision 6)."""
    path = Path(REPO / "config" / "conversation" / "messages.en.yaml")
    messages = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    assert [key for key, text in messages.items() if "{title}" in str(text)] == []


async def test_a_request_kept_for_after_is_worded_about_its_goal(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    noted = await chat.say(
        "also explain it after this", reading=wants("TOY_EXPLAIN", When.AFTER, "after this")
    )
    assert noted.understanding is not None
    assert noted.understanding.rule == "request.after"
    said = texts(noted.messages)
    # The request kept for after runs in the background; its answer comes
    # before the front question, its own question is held.
    assert said == f"{WORDED}\nHere is the explanation.\nHow would you like to pay?"
    (asked,) = lines.requests[-1].lines
    assert asked.kind.value == "noted"
    assert asked.goal is not None
    assert asked.goal.about == "Customer wants something explained"
    assert [(r.kind, r.source) for r in noted.understanding.lines] == [("noted", "model")]


async def test_a_tapped_turn_keeps_the_configured_lines_with_no_model_call(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    calls = len(lines.requests)
    tapped = await chat.say(button=intent_payload("TOY_PAY"))
    assert "We're in the middle of that already." in texts(tapped.messages)
    assert len(lines.requests) == calls
    assert tapped.understanding is not None
    assert [(r.kind, r.source) for r in tapped.understanding.lines] == [
        ("still_needed", "configured")
    ]


async def test_a_worded_question_is_asked_again_in_the_same_words(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await _open_elsewhere(chat)
    lines.text = REPEAT_WORDED
    asked = await chat.say("pay my invoice", reading=wants("TOY_PAY", When.NOW))
    assert asked.understanding is not None
    assert asked.understanding.rule == "request.repeat"
    assert texts(asked.messages) == REPEAT_WORDED
    (line,) = lines.requests[-1].lines
    assert line.kind.value == "repeat_open"
    calls = len(lines.requests)
    off = Reading(
        answer=Answer(kind=AnswerKind.VALUE, value="hmm", whole_message=True, confidence=0.9)
    )
    again = await chat.say("hmm", reading=off)
    assert REPEAT_WORDED in texts(again.messages)
    assert len(lines.requests) == calls  # no new wording: the stored words are shown


async def test_a_line_that_names_a_workflow_is_never_sent(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """The model's line goes through the checks in `ModelLinePhraser`; here the scripted
    phraser stands in for the model, so this checks the configured fallback carries no
    title even when the workflow has one."""
    async with chat_harness(frozen_clock, seeded_ids) as chat:
        await chat.start()
        await chat.say(button=intent_payload("TOY_PAY"))
        noted = await chat.say("explain later", reading=wants("TOY_EXPLAIN", When.AFTER, "later"))
        assert "Toy explanation" not in texts(noted.messages)
        assert "Got it. That comes next, after this one." in texts(noted.messages)


def test_no_configured_line_describes_the_bots_own_work() -> None:
    """Owner rule: the customer never learns what happens inside; the plain lines for a stop,
    going back and what is next speak about the customer's next step."""
    path = Path(REPO / "config" / "conversation" / "messages.en.yaml")
    messages = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    keys = ("cancelled", "back_to", "next_paused", "next_queued", "menu_instead", "cannot_cancel")
    inside = ("stop", "paus", "queue", "resum", "cancel", "workflow", "process")
    said = {key: str(messages[key]).casefold() for key in keys}
    assert {
        key: [w for w in inside if w in text]
        for key, text in said.items()
        if any(w in text for w in inside)
    } == {}
