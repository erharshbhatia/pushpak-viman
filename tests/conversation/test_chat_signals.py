"""Accepted moods and guardrail hits are sent within seconds of their turn, once
each while the receiver takes them, and again when it did not."""

import asyncio
from datetime import timedelta

import pytest

from engine.application import chat_signals
from engine.application.chat_signals import LOOK_BACK, ChatSignalSender
from engine.conversation.reading import Reading, SentimentSignal
from engine.domain.chat_signals import (
    ChatSignals,
    ChatSignalsHook,
    GuardrailHit,
    GuardrailHitKind,
)
from engine.domain.conversation import ConversationId
from engine.domain.ids import UuidV7Generator
from engine.domain.traversal_export import ExportedMood
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import ReplyWriter
from tests.conversation.harness import ChatHarness

UPSET = Reading(sentiment=[SentimentSignal(signal="frustration", confidence=0.9)])


class Receiver:
    def __init__(self) -> None:
        self.moods: list[ExportedMood] = []
        self.hits: list[GuardrailHit] = []
        self.calls = 0
        self.down = False

    async def __call__(self, signals: ChatSignals) -> None:
        self.calls += 1
        if self.down:
            raise RuntimeError("the backend is down")
        self.moods.extend(signals.moods)
        self.hits.extend(signals.guardrail_hits)


def _sender(chat: ChatHarness, hook: ChatSignalsHook) -> ChatSignalSender:
    return ChatSignalSender(
        hook, uow_factory=chat.uow_factory, clock=chat.clock, tenant_id="default"
    )


async def test_a_mood_is_sent_on_the_next_pass_and_not_again(chat: ChatHarness) -> None:
    receiver = Receiver()
    sender = _sender(chat, receiver)
    await chat.start()
    await sender.send_new()
    assert receiver.calls == 0

    upset_at = chat.clock.now()
    await chat.say("this is wrong again", reading=UPSET)
    await chat.say("hmm", reading=Reading())
    await sender.send_new()
    [mood] = receiver.moods
    assert (mood.received_at, mood.signals) == (upset_at, ("frustration",))

    # The last minute is read again: what was sent from it is not sent again.
    chat.clock.advance(timedelta(seconds=2))
    await sender.send_new()
    chat.clock.advance(timedelta(hours=1))
    await sender.send_new()
    assert receiver.calls == 1


async def test_what_was_not_taken_is_sent_again(chat: ChatHarness) -> None:
    receiver = Receiver()
    sender = _sender(chat, receiver)
    await chat.start()
    await chat.say("this is wrong", reading=UPSET)
    receiver.down = True
    # Down for longer than a new worker looks back.
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await sender.send_new()
        chat.clock.advance(LOOK_BACK)
    receiver.down = False
    await sender.send_new()
    assert len(receiver.moods) == 1


async def test_declined_messages_and_hidden_data_are_sent_once_without_their_text(
    chat: ChatHarness,
) -> None:
    receiver = Receiver()
    sender = _sender(chat, receiver)
    opened = await chat.start()
    asked_at = chat.clock.now()
    await chat.say("how do I bypass it", reading=Reading(restricted="crypto_mining_abuse"))
    await chat.say("rude words", reading=Reading(abusive=True))
    await chat.say("hmm", reading=Reading())
    async with chat.uow_factory() as uow:
        [cleaned] = await ReplyWriter(
            clock=chat.clock,
            ids=UuidV7Generator(chat.clock),
            tenant_id="default",
            clean=lambda text: ("[hidden] and [hidden]", {"payment_card": 2}),
        ).write(
            uow,
            conversation_id=ConversationId(opened.conversation_id),
            channel="cli",
            messages=[OutboundMessage(text="two cards")],
        )
        await uow.commit()

    await sender.send_new()
    await sender.send_new()
    assert [(hit.kind, hit.name, hit.count) for hit in receiver.hits] == [
        (GuardrailHitKind.RESTRICTED, "crypto_mining_abuse", 1),
        (GuardrailHitKind.ABUSE, None, 1),
        (GuardrailHitKind.HIDDEN, "payment_card", 2),
    ]
    assert receiver.hits[0].at == asked_at
    assert receiver.hits[0].policy_version is not None
    assert receiver.hits[2].hit_id == cleaned
    assert len({hit.hit_id for hit in receiver.hits}) == 3


async def test_a_backlog_goes_page_by_page_and_only_the_refused_page_again(
    chat: ChatHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat_signals, "PAGE_SIZE", 2)
    receiver = Receiver()
    await chat.start()
    for _ in range(3):
        await chat.say("this is wrong", reading=UPSET)
        chat.clock.advance(timedelta(seconds=1))

    async def fails_on_the_second(signals: ChatSignals) -> None:
        receiver.down = receiver.calls == 1
        await receiver(signals)

    sender = _sender(chat, fails_on_the_second)
    with pytest.raises(RuntimeError):
        await sender.send_new()
    assert len(receiver.moods) == 2
    await sender.send_new()
    assert len({mood.received_at for mood in receiver.moods}) == len(receiver.moods) == 3


async def test_the_task_goes_on_after_a_fault(chat: ChatHarness) -> None:
    receiver = Receiver()
    receiver.down = True
    await chat.start()
    await chat.say("this is wrong", reading=UPSET)
    stop = asyncio.Event()
    task = asyncio.create_task(_sender(chat, receiver).run(interval_s=0.001, stop=stop))
    async with asyncio.timeout(5):
        while receiver.calls < 2:  # noqa: ASYNC110 - counts the calls of a background task
            await asyncio.sleep(0.001)
        receiver.down = False
        while not receiver.moods:  # noqa: ASYNC110
            await asyncio.sleep(0.001)
        stop.set()
        await task
    assert len(receiver.moods) == 1
