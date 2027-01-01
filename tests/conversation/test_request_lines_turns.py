"""Every line about another request is worded by
the model, on every turn (taps included) and in the background listener; the start line covers
the requests kept for after and a message with more requests than are kept; and a fallback
names the request by its intent's `about` phrase when the graph declares one."""

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest

from engine.conversation.lines import ConfiguredLines, Goal, LineAsk, LineKind, LinePhraser
from engine.conversation.listener import ConversationOutcomeListener
from engine.conversation.messages import load_messages
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Reading, Request, When
from engine.conversation.replies import Replies
from engine.domain.clock import FrozenClock, SystemClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator, UuidV7Generator
from engine.response.composer import Composer
from engine.response.outbox import ReplyWriter
from engine.routing.catalog import IntentCatalog
from engine.routing.router import Router
from tests.conversation.harness import GRAPHS, REPO, ChatHarness, chat_harness, choice, texts
from tests.conversation.test_acknowledgement_turns import ScriptedLines
from tests.graph_fixtures import load_registry

WORDED = "Of course, I'll help with that, and with your other request right after."
ABOUT = "getting it explained"
STARTING_ALSO_ABOUT = f"Of course. Let's start with this, and then get to {ABOUT}."


@pytest.fixture
def lines() -> ScriptedLines:
    return ScriptedLines(text=WORDED)


@pytest.fixture
async def chat(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, lines: ScriptedLines
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(frozen_clock, seeded_ids, line_phraser=lines) as harness:
        yield harness


@pytest.fixture
def graphs_with_about(tmp_path: Path) -> Path:
    """The test graphs, with an authored `about` phrase on TOY_EXPLAIN."""
    target = tmp_path / "graphs"
    shutil.copytree(GRAPHS, target)
    path = target / "toy_explain" / "graph.yaml"
    text = path.read_text(encoding="utf-8")
    label = '    menu_label: {en: "Explain it to me", hi: "मुझे समझाइए"}\n'
    assert label in text
    path.write_text(text.replace(label, f"{label}    about: {ABOUT}\n"), encoding="utf-8")
    return target


def both(*, more: bool = False) -> Reading:
    return Reading(
        requests=[
            Request(intent="TOY_PAY", confidence=0.9),
            Request(intent="TOY_EXPLAIN", confidence=0.9),
        ],
        more_requests=more,
    )


def after(intent: str, quote: str) -> Reading:
    return Reading(
        requests=[Request(intent=intent, when=When.AFTER, when_quote=quote, confidence=0.9)]
    )


async def test_a_start_that_keeps_another_request_says_one_line_covering_both(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    reply = await chat.say("pay and explain", reading=both())
    assert reply.understanding is not None
    assert reply.understanding.rule == "request.start"
    # The explanation runs in the background; its answer is sent before the
    # front question, its own question is held.
    assert (
        texts(reply.messages) == f"{WORDED}\nHere is the explanation.\nHow would you like to pay?"
    )
    (asked,) = lines.requests[-1].lines
    assert asked.kind is LineKind.START
    assert asked.goal is not None
    assert asked.goal.about == "Customer wants to make a toy payment"
    assert [g.about for g in asked.also] == ["Customer wants something explained"]
    assert not asked.more
    assert [(r.kind, r.source) for r in reply.understanding.lines] == [("start", "model")]


async def test_a_message_with_more_requests_than_kept_says_so_in_the_start_line(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    reply = await chat.say("pay, explain and two more things", reading=both(more=True))
    assert reply.understanding is not None
    assert reply.understanding.rule == "request.start"
    (asked,) = lines.requests[-1].lines
    assert asked.kind is LineKind.START
    assert asked.more
    assert asked.fallback.endswith("After these, you can bring up anything else you need.")


async def test_a_tapped_turn_words_the_line_about_the_next_request(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    """The request line is worded although no model read the tap; the other
    lines of a tap keep their configured text (`test_conversation_lines_turns.py`). The
    request kept for after ran in the background, so it is handed over."""
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    await chat.say("also explain it after this", reading=after("TOY_EXPLAIN", "after this"))
    await chat.say(button=choice(started.messages, "UPI"))
    lines.text = "Now let me make sure the explanation was clear for you."
    ended = await chat.say("no")
    assert ended.understanding is not None
    assert ended.understanding.reading is None  # nothing read the message: a form match
    said = texts(ended.messages)
    assert said.endswith("Now let me make sure the explanation was clear for you.\nIs that clear?")
    (asked,) = lines.requests[-1].lines
    assert asked.kind is LineKind.HAND_OVER
    assert asked.goal is not None
    assert asked.goal.about == "Customer wants something explained"
    assert lines.requests[-1].internal  # checked against the internal names
    assert ("handover", "model") in [(r.kind, r.source) for r in ended.understanding.lines]


async def test_the_background_listener_words_the_line_about_the_next_request(
    chat: ChatHarness, lines: ScriptedLines
) -> None:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    tid = started.understanding.target_traversal_id if started.understanding else None
    await chat.say("also explain it after this", reading=after("TOY_EXPLAIN", "after this"))
    await chat.say(button=choice(started.messages, "UPI"))
    await chat.say("yes")  # confirmed: the payment waits for its callback
    await chat.delivered()
    calls = len(lines.requests)
    lines.text = "Now let's make sure the explanation was clear for you."
    await chat.signal((await chat.traversal(tid)).id, source="toy_payment", key="toy-ref")
    said = texts(await chat.delivered())
    assert "Payment received." in said
    # The explanation ran in the background; it is handed over, no offer.
    assert said.endswith("Now let's make sure the explanation was clear for you.\nIs that clear?")
    (request,) = lines.requests[calls:]
    (asked,) = request.lines
    assert asked.kind is LineKind.HAND_OVER
    assert request.turn_id is None
    assert request.internal


async def test_fallbacks_name_the_request_by_its_about_phrase(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, graphs_with_about: Path
) -> None:
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs_with_about) as chat:
        await chat.start()
        reply = await chat.say("pay and explain", reading=both())
        assert texts(reply.messages) == (
            f"{STARTING_ALSO_ABOUT}\nHere is the explanation.\nHow would you like to pay?"
        )
        await chat.say("UPI")
        ended = await chat.say("no")
        assert texts(ended.messages).endswith(f"Let's move on to {ABOUT}.\nIs that clear?")


async def test_fallbacks_stay_plain_without_an_about_phrase(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with chat_harness(frozen_clock, seeded_ids) as chat:
        await chat.start()
        reply = await chat.say("pay and explain", reading=both())
        assert texts(reply.messages) == (
            "Of course. Let's start with this, and then get to your other requests."
            "\nHere is the explanation.\nHow would you like to pay?"
        )
        assert reply.understanding is not None
        (record,) = reply.understanding.lines
        assert (record.kind, record.source, record.graph, record.also, record.more) == (
            "start",
            "configured",
            "toy_pay",
            ["toy_explain"],
            False,
        )
        await chat.say("UPI")
        ended = await chat.say("no")
        assert texts(ended.messages).endswith(
            "Let's move on to your other request.\nIs that clear?"
        )


def _listener(lines: LinePhraser) -> ConversationOutcomeListener:
    registry = load_registry(GRAPHS)
    replies = Replies(load_messages(REPO / "config" / "conversation"))
    return ConversationOutcomeListener(
        composer=Composer(phraser=None),
        replies=replies,
        writer=ReplyWriter(clock=SystemClock(), ids=UuidV7Generator(SystemClock()), tenant_id="t"),
        graphs=registry,
        router=Router(IntentCatalog.from_graphs(registry.active_roots())),
        tenant_id="t",
        clock=SystemClock(),
        lines=lines,
    )


async def test_the_hand_over_line_is_worded_and_keeps_its_fallback_when_not() -> None:
    """The API part 5 calls when the background request comes to the front."""
    replies = Replies(load_messages(REPO / "config" / "conversation"))
    goal = Goal(about="Customer wants something explained", phrase=ABOUT)
    text = replies.about_fallback(LineKind.HAND_OVER, goal)
    assert text == f"Let's move on to {ABOUT}."
    ask = LineAsk(kind=LineKind.HAND_OVER, fallback=text, goal=goal)
    scripted = ScriptedLines(text="Now, let's get that explained for you.")
    worded = await _listener(scripted).worded(
        ask, replies.plain(text), conversation_id=ConversationId(uuid4()), turn_id=None
    )
    assert worded.text == "Now, let's get that explained for you."
    (request,) = scripted.requests
    assert [a.kind for a in request.lines] == [LineKind.HAND_OVER]
    plain = await _listener(ConfiguredLines()).worded(
        ask, replies.plain(text), conversation_id=ConversationId(uuid4()), turn_id=None
    )
    assert plain.text == text
