"""A new request is acknowledged before its first question, worded by a model when
a model read the message, the configured line when not (a tap: no model call); never on a
resume, an answer or the emergency. The line goes out before the run's first message."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest

from engine.conversation.lines import LineRecord, LineRequest, Worded
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading, Request, When
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness, texts

ACK = "Of course, let me help you with that."
WORDED = "Of course, let me get that explanation for you."


@dataclass
class ScriptedLines:
    """Implements `LinePhraser`: words every line with `text` (as a model would) and keeps
    each request; the checks on real model text are in `test_lines.py`."""

    text: str = WORDED
    requests: list[LineRequest] = field(default_factory=list)

    async def word(self, request: LineRequest) -> Worded:
        self.requests.append(request)
        return Worded(
            texts=tuple(self.text for _ in request.lines),
            records=tuple(
                LineRecord(kind=line.kind.value, source="model", ms=5) for line in request.lines
            ),
        )


@pytest.fixture
def lines() -> ScriptedLines:
    return ScriptedLines()


@pytest.fixture
async def chat(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, lines: ScriptedLines
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids, line_phraser=lines) as harness:
        yield harness


def wants(intent: str, when: When = When.NOW) -> Reading:
    return Reading(requests=[Request(intent=intent, when=when, confidence=0.9)])


async def test_a_typed_start_is_acknowledged_by_the_model_before_the_run_speaks(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.delivered()
    reply = await chat.say("please explain my usage", reading=wants("TOY_EXPLAIN"))
    said = [m.text for m in reply.messages]
    assert said[0] == WORDED
    assert said.index(WORDED) < said.index("Here is the explanation.")
    delivered = [m.text for m in await chat.delivered()]
    assert delivered.index(WORDED) < delivered.index("Here is the explanation.")
    (request,) = lines.requests
    (asked,) = request.lines
    assert asked.kind.value == "start"
    assert asked.goal is not None
    assert asked.goal.about == "Customer wants something explained"
    assert not asked.switched
    assert request.message == "please explain my usage"
    assert "toy_explain" in request.internal
    assert "toy explanation" in request.internal
    assert reply.understanding is not None
    assert [(r.kind, r.source) for r in reply.understanding.lines] == [("start", "model")]


async def test_a_menu_tap_gets_the_configured_line_with_no_model_call(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    reply = await chat.say(button=intent_payload("TOY_PAY"))
    assert texts(reply.messages) == f"{ACK}\nHow would you like to pay?"
    assert lines.requests == []
    assert reply.understanding is not None
    assert reply.understanding.model_calls == 0
    assert [(r.kind, r.source) for r in reply.understanding.lines] == [("start", "configured")]


async def test_a_switch_now_is_acknowledged_as_switched(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    reply = await chat.say("explain it first", reading=wants("TOY_EXPLAIN", When.NOW))
    assert reply.understanding is not None
    assert reply.understanding.action_kind == "PauseAndStart"
    (asked,) = lines.requests[-1].lines
    assert asked.switched


async def test_a_stop_with_a_want_is_acknowledged_as_switched(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    reading = Reading(
        control=Control.STOP,
        wants=True,
        requests=[Request(intent="TOY_EXPLAIN", when=When.NOW, confidence=0.9)],
    )
    await chat.say("don't want to pay, explain instead", reading=reading)
    start = [line for line in lines.requests[-1].lines if line.kind.value == "start"]
    assert len(start) == 1
    assert start[0].switched


async def test_an_answer_and_a_resume_are_not_acknowledged(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    await chat.say(button=intent_payload("TOY_PAY"))
    answered = await chat.say(button="UPI")
    assert answered.understanding is not None
    assert answered.understanding.lines == []
    asked = await chat.say("I want to pay", reading=wants("TOY_PAY"))
    assert asked.understanding is not None
    assert all(r.kind != "start" for r in asked.understanding.lines)


async def test_the_emergency_is_never_acknowledged(chat: ChatHarness) -> None:
    await chat.start()
    reply = await chat.say("there are sparks", reading=Reading(hazard=True))
    assert reply.understanding is not None
    assert reply.understanding.target_graph == "toy_alarm"
    assert ACK not in texts(reply.messages)
    assert WORDED not in texts(reply.messages)
