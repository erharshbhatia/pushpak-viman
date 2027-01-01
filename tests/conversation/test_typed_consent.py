"""Typed consent to a confirmation that gates a write.

`toy_send` asks "Shall I link reference 4321?" and its "yes" runs a confirmed write. A typed
yes the rules accept is taken as `typed_consent` says: as read (`reading`), only after the
consent check passes (`verified`), or never (`form_only`: only a tap, the option number or
the exact label). Readings and verdicts are constructed; the live measure is
`test_typed_consent_live.py`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from engine.conversation.consent import ConsentVerdict
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Answer, AnswerKind, Reading
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalStatus
from tests.conversation.harness import ChatHarness, chat_harness, choice, texts

GRAPHS = Path(__file__).parent / "fixtures" / "consent_graphs"
ASKED = "Shall I link reference 4321?"
BY_BUTTON = "Please tap Yes"


@asynccontextmanager
async def consent_chat(
    clock: FrozenClock, ids: IdGenerator, mode: str
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(clock, ids, graphs_dir=GRAPHS, typed_consent=mode) as chat:
        yield chat


def typed(value: str) -> Reading:
    """The reading's whole-message yes or no, at full confidence."""
    return Reading(
        answer=Answer(kind=AnswerKind.CONFIRM, value=value, whole_message=True, confidence=1.0)
    )


REQUEST_LIKE = ConsentVerdict(
    replies_yes=False,
    asks_for_something=True,
    asks_question=False,
    adds_condition=False,
    confidence=0.9,
)


async def _asked(chat: ChatHarness) -> str | None:
    reply = await chat.say(button=intent_payload("TOY_SEND"))
    assert ASKED in texts(reply.messages)
    return reply.understanding.target_traversal_id if reply.understanding else None


async def test_reading_mode_takes_the_readings_yes(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with consent_chat(frozen_clock, seeded_ids, "reading") as chat:
        run = await _asked(chat)
        reply = await chat.say("link it", reading=typed("yes"))
        assert reply.understanding is not None
        assert reply.understanding.rule == "answer"
        assert "Linked." in texts(reply.messages)
        assert chat.consent.requests == []
        assert (await chat.traversal(run)).status is TraversalStatus.COMPLETED


async def test_verified_mode_writes_only_after_the_check_passes(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with consent_chat(frozen_clock, seeded_ids, "verified") as chat:
        run = await _asked(chat)
        reply = await chat.say("haan kar do", reading=typed("yes"))
        understanding = reply.understanding
        assert understanding is not None
        assert understanding.rule == "answer.verified"
        assert understanding.model_calls == 2
        assert understanding.consent is not None
        assert understanding.consent.consents
        assert "Linked." in texts(reply.messages)
        [checked] = chat.consent.requests
        assert (checked.question, checked.text) == (ASKED, "haan kar do")
        assert checked.options == ("Yes", "No")
        assert (await chat.traversal(run)).status is TraversalStatus.COMPLETED


@pytest.mark.parametrize("verdict", [REQUEST_LIKE, None])
async def test_verified_mode_asks_again_when_the_check_does_not_pass(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, verdict: ConsentVerdict | None
) -> None:
    """The live misread: "I want it linked" read as a whole, confident yes. The check says it
    asks for something (or no model answered): no write; the question with its buttons."""
    async with consent_chat(frozen_clock, seeded_ids, "verified") as chat:
        run = await _asked(chat)
        chat.consent.verdicts.append(verdict)
        reply = await chat.say("I want it linked", reading=typed("yes"))
        understanding = reply.understanding
        assert understanding is not None
        assert understanding.rule == "answer.unverified"
        assert understanding.action_kind == "Reask"
        assert understanding.consent is not None
        assert not understanding.consent.consents
        shown = texts(reply.messages)
        assert BY_BUTTON in shown
        assert ASKED in shown
        assert "Linked." not in shown
        assert choice(reply.messages, "Yes")
        assert (await chat.traversal(run)).status is TraversalStatus.AWAITING_INPUT
        # The tap still consents, with no check.
        tapped = await chat.say(button=choice(reply.messages, "Yes"))
        assert "Linked." in texts(tapped.messages)
        assert len(chat.consent.requests) == 1


async def test_form_only_mode_never_takes_typed_consent(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with consent_chat(frozen_clock, seeded_ids, "form_only") as chat:
        run = await _asked(chat)
        reply = await chat.say("yes please", reading=typed("yes"))
        assert reply.understanding is not None
        assert reply.understanding.rule == "answer.form_only"
        assert reply.understanding.model_calls == 1
        assert BY_BUTTON in texts(reply.messages)
        assert "Linked." not in texts(reply.messages)
        assert chat.consent.requests == []
        assert (await chat.traversal(run)).status is TraversalStatus.AWAITING_INPUT
        # The exact label, typed, is a form match: it consents.
        labelled = await chat.say("Yes")
        assert "Linked." in texts(labelled.messages)
        assert (await chat.traversal(run)).status is TraversalStatus.COMPLETED


@pytest.mark.parametrize("mode", ["verified", "form_only"])
async def test_a_typed_whole_no_still_declines(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, mode: str
) -> None:
    async with consent_chat(frozen_clock, seeded_ids, mode) as chat:
        await _asked(chat)
        reply = await chat.say("nahi rehne do", reading=typed("no"))
        assert reply.understanding is not None
        assert reply.understanding.rule == "answer"
        assert "Okay, not linked." in texts(reply.messages)
        assert chat.consent.requests == []
