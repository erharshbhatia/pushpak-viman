"""Explicit reply-language controls preserve workflow state and never consent to a write.

Readings are constructed at the policy seam; these tests do not simulate model accuracy.
"""

import shutil
from pathlib import Path
from uuid import UUID

import pytest

from engine.conversation.dispatch import Dispatcher
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Answer, AnswerKind, Reading, Request
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import FrozenClock
from engine.domain.conversation import AskingKind, ConversationId, ConversationQuestion
from engine.domain.ids import IdGenerator
from engine.domain.language import ReplyLanguage, supported_language
from engine.domain.turn import TurnId
from tests.conversation.carry_vocabulary import HOOK
from tests.conversation.harness import GRAPHS, ChatHarness, chat_harness, choice, texts


async def _confirmation(chat: ChatHarness) -> tuple[UUID, str]:
    await chat.start()
    started = await chat.say(button=intent_payload("TOY_PAY"))
    assert started.understanding is not None
    run = started.understanding.target_traversal_id
    assert run is not None
    await chat.say(button=choice(started.messages, "UPI"))
    return started.conversation_id, run


@pytest.mark.parametrize(
    ("code", "expected"),
    [("HI-in", "hi"), (" bn ", "bn"), ("en-US", "en"), ("es", None), ("unsupported", None)],
)
def test_only_supported_reply_languages_are_accepted(
    code: str, expected: ReplyLanguage | None
) -> None:
    assert supported_language(code) == expected


async def test_a_language_request_repeats_the_question_without_answering_or_changing_locale(
    chat: ChatHarness,
) -> None:
    cid, run = await _confirmation(chat)
    before = await chat.traversal(run)
    pending = (await chat.delivered())[-1]

    reply = await chat.say(
        "yes, but speak Bengali",
        reading=Reading(
            language="en",
            requested_language="bn-IN",
            answer=Answer(
                kind=AnswerKind.CONFIRM, value="yes", whole_message=False, confidence=1.0
            ),
        ),
    )

    assert reply.understanding is not None
    assert reply.understanding.rule == "language.change"
    assert texts(reply.messages) == "From now on I'll reply in Bengali.\n\nPay with UPI?"
    assert len(reply.messages) == 1
    assert reply.messages[0].choices == pending.choices
    assert reply.messages[0].digits == pending.digits
    assert reply.messages[0].link == pending.link
    assert {m.reply_language for m in reply.messages} == {"bn"}
    assert await chat.traversal(run) == before
    assert chat.consent.requests == []
    async with chat.uow_factory() as uow:
        state = await uow.conversation_states.load(ConversationId(cid))
    assert state is not None
    assert state.state.language == "en"


async def _held(chat: ChatHarness, cid: UUID) -> ReplyLanguage | None:
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(ConversationId(cid))
    assert record is not None
    return record.state.reply_language


async def test_a_language_request_and_a_request_in_one_message_are_both_done(
    chat: ChatHarness,
) -> None:
    """The switch is said first, then the request's own question."""
    await chat.start()
    reply = await chat.say(
        "make my toy payment, and talk in English",
        reading=Reading(
            language="en",
            requested_language="en",
            requests=[Request(intent="TOY_PAY", confidence=0.95)],
        ),
    )
    assert reply.understanding is not None
    assert reply.understanding.target_traversal_id is not None
    assert reply.messages[0].text.endswith("From now on I'll reply in English.")
    assert reply.messages[0].reply_language == "en"
    assert len(reply.messages) > 1
    assert reply.messages[-1].choices
    assert await _held(chat, reply.conversation_id) == "en"


async def test_an_unsupported_language_beside_a_request_still_starts_the_request(
    chat: ChatHarness,
) -> None:
    """The customer is told which languages there are, the language kept with the
    conversation stays, and what they asked for is still done."""
    await chat.start()
    asked = await chat.say("talk in bengali", reading=Reading(requested_language="bn"))
    reply = await chat.say(
        "make my toy payment, and talk in Spanish",
        reading=Reading(
            requested_language="es", requests=[Request(intent="TOY_PAY", confidence=0.95)]
        ),
    )
    assert reply.understanding is not None
    assert reply.understanding.target_traversal_id is not None
    assert "English, Hindi and Bengali" in reply.messages[0].text
    assert reply.messages[0].reply_language is None
    assert reply.messages[-1].choices
    assert await _held(chat, asked.conversation_id) == "bn"


async def test_the_language_asked_for_is_kept_until_another_is_asked_for(
    chat: ChatHarness,
) -> None:
    await chat.start()
    asked = await chat.say("talk in bengali", reading=Reading(requested_language="bn"))
    cid = asked.conversation_id
    assert await _held(chat, cid) == "bn"
    await chat.say("what can you do for me", reading=Reading(language="en"))
    await chat.say("speak Spanish", reading=Reading(requested_language="es"))
    assert await _held(chat, cid) == "bn"
    await chat.say("now Hindi", reading=Reading(requested_language="hi"))
    assert await _held(chat, cid) == "hi"


async def test_a_language_already_said_is_kept_when_the_turn_then_fails(
    chat: ChatHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "From now on I'll reply in English" is sent before the request beside it starts. If
    that start then fails, the customer was still told so: the language holds."""
    await chat.start()
    first = await chat.say("talk in bengali", reading=Reading(requested_language="bn"))
    cid = ConversationId(first.conversation_id)

    async def fails(*_: object, **__: object) -> None:
        raise RuntimeError("start failed")

    monkeypatch.setattr(Dispatcher, "_start", fails)
    reading = Reading(
        language="en",
        requested_language="en",
        requests=[Request(intent="TOY_PAY", confidence=0.95)],
    )
    failed = await chat.say("make my toy payment, and talk in English", reading=reading)
    assert failed.understanding is None or failed.understanding.act == "ABANDONED"
    async with chat.uow_factory() as uow:
        record = await uow.conversation_states.load(cid)
    assert record is not None
    assert record.state.reply_language == "en"


async def test_an_unsupported_language_prompts_without_consuming_the_pending_question(
    chat: ChatHarness,
) -> None:
    _, run = await _confirmation(chat)
    before = await chat.traversal(run)
    pending = (await chat.delivered())[-1]

    unsupported = await chat.say("speak Spanish", reading=Reading(requested_language="es"))

    assert unsupported.understanding is not None
    assert unsupported.understanding.rule == "language.unsupported"
    assert "English, Hindi and Bengali" in texts(unsupported.messages)
    assert len(unsupported.messages) == 1
    assert unsupported.messages[0].text.endswith(pending.text)
    assert unsupported.messages[0].choices == pending.choices
    assert unsupported.messages[0].reply_language is None
    assert await chat.traversal(run) == before
    accepted = await chat.say("Hindi", reading=Reading(requested_language="hi"))
    assert texts(accepted.messages).endswith("Pay with UPI?")
    assert await chat.traversal(run) == before


async def test_an_unsupported_language_keeps_the_pending_keypad_prompt(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    graphs = Path(__file__).parent / "fixtures" / "carry_graphs"
    async with chat_harness(
        frozen_clock, seeded_ids, graphs_dir=graphs, extension_hooks=[HOOK]
    ) as chat:
        await chat.start()
        asked = await chat.say(button=intent_payload("TOY_USAGE"))
        pending = asked.messages[-1]
        reply = await chat.say("speak Spanish", reading=Reading(requested_language="es"))

    assert len(reply.messages) == 1
    assert reply.messages[0].reply_language is None
    assert reply.messages[0].text.endswith(pending.text)
    assert reply.messages[0].digits == pending.digits == 4


async def test_language_repetition_preserves_the_conversations_question_and_counters(
    chat: ChatHarness,
) -> None:
    cid, run = await _confirmation(chat)
    traversal = await chat.traversal(run)
    gateway = chat.engine.handle_turn._gateway
    token = gateway.lease_token("language-test")
    record = await gateway.acquire(ConversationId(cid), owner=token)
    assert record is not None
    asking = ConversationQuestion(
        kind=AskingKind.REPEAT_OPEN,
        objective=traversal.case_id,
        intent="TOY_PAY",
        title="Toy payment",
        run=traversal.id,
        asked_at=chat.clock.now(),
        times_asked=2,
    )
    try:
        async with chat.uow_factory() as uow:
            await uow.conversation_states.save(
                ConversationId(cid),
                record.state.model_copy(
                    update={
                        "asking": asking,
                        "unclear_turns": 1,
                        "menu_turns": 2,
                        "unfit_answers": 1,
                    }
                ),
                expected_version=record.version,
                owner=token,
                now=chat.clock.now(),
            )
            await uow.commit()
    finally:
        await gateway.release(ConversationId(cid), owner=token)

    reply = await chat.say("use Hindi", reading=Reading(requested_language="hi"))

    assert "Do you want to go on with it?" in texts(reply.messages)
    async with chat.uow_factory() as uow:
        saved = await uow.conversation_states.load(ConversationId(cid))
    assert saved is not None
    assert saved.state.asking == asking
    assert (saved.state.unclear_turns, saved.state.menu_turns, saved.state.unfit_answers) == (
        1,
        2,
        1,
    )
    assert await chat.traversal(run) == traversal


async def test_a_duplicate_language_request_replays_its_reply_without_redelivery(
    chat: ChatHarness,
) -> None:
    await _confirmation(chat)
    await chat.delivered()
    first = await chat.say(
        "speak Hindi", msg_id="language-1", reading=Reading(requested_language="hi")
    )
    assert {m.reply_language for m in await chat.delivered()} == {"hi"}
    reads = len(chat.reader.requests)

    duplicate = await chat.say("speak Hindi", msg_id="language-1")

    assert duplicate.duplicate
    assert duplicate.messages == first.messages
    assert len(chat.reader.requests) == reads
    assert await chat.delivered() == []


async def test_a_language_request_does_not_retime_an_open_wait(chat: ChatHarness) -> None:
    _, run = await _confirmation(chat)
    await chat.say("Yes")
    before = await chat.traversal(run)
    assert before.wait is not None

    reply = await chat.say("use Bengali", reading=Reading(requested_language="bn"))

    assert reply.understanding is not None
    assert reply.understanding.rule == "language.change"
    assert await chat.traversal(run) == before


async def test_speaking_an_unsupported_language_prompts_without_an_explicit_switch(
    chat: ChatHarness,
) -> None:
    _, run = await _confirmation(chat)
    before = await chat.traversal(run)
    reply = await chat.say("ayuda por favor", reading=Reading(language="es"))
    assert reply.understanding is not None
    assert reply.understanding.rule == "language.unsupported"
    assert "English, Hindi and Bengali" in texts(reply.messages)
    assert all(m.reply_language is None for m in reply.messages)
    assert await chat.traversal(run) == before


async def test_a_trusted_voice_language_control_cannot_be_taken_as_yes(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, tmp_path: Path
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    for graph in graphs.rglob("graph.yaml"):
        graph.write_text(graph.read_text().replace("channels: [CLI]", "channels: [CLI, VOICE]"))
    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as chat:
        await _voice_language_control(chat)


async def _voice_language_control(chat: ChatHarness) -> None:
    def message(
        key: str,
        *,
        text: str | None = None,
        button: str | None = None,
        requested: str | None = None,
    ) -> InboundMessage:
        return InboundMessage(
            channel="voice",
            contact_channel="VOICE",
            user_key="445550000001",
            channel_msg_id=key,
            text=text,
            button=button,
            metadata={"channel": "VOICE", "languageRequest": requested, "effectiveLanguage": "bn"},
        )

    started = await chat.engine.handle_turn(message("start", button=intent_payload("TOY_PAY")))
    assert started.understanding is not None
    run = started.understanding.target_traversal_id
    assert run is not None
    await chat.engine.handle_turn(message("option", button=choice(started.messages, "UPI")))
    before = await chat.traversal(run)

    reply = await chat.engine.handle_turn(message("language", text="yes", requested="hi"))

    assert reply.understanding is not None
    assert (
        reply.understanding.source,
        reply.understanding.rule,
        reply.understanding.model_calls,
    ) == ("form", "language.change", 0)
    assert not chat.reader.requests
    assert not chat.consent.requests
    assert texts(reply.messages).endswith("Pay with UPI?")
    assert {m.reply_language for m in reply.messages} == {"hi"}
    assert await chat.traversal(run) == before
    async with chat.uow_factory() as uow:
        stored = await uow.turns.get(TurnId(reply.turn_id))
    assert stored is not None
    assert stored.content["meta"] == {
        "channel": "VOICE",
        "languageRequest": "hi",
        "effectiveLanguage": "bn",
    }

    # An ASR code alone cannot suppress a genuine report of danger.
    chat.reader.readings.append(Reading(hazard=True, language="es"))
    alarm = await chat.engine.handle_turn(
        message("alarm", text="there is smoke", requested="unsupported")
    )
    assert alarm.understanding is not None
    assert alarm.understanding.rule == "hazard.model"
    assert all(m.reply_language is None for m in alarm.messages)
    assert chat.reader.requests[-1].text == "there is smoke"
