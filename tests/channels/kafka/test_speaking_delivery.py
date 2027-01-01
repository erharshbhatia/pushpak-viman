"""Kafka delivery with the speaking step, on memory storage.

The `ReplySpeaker` here is written by the test (it is the port, not a model): what it returns
stands for texts that already passed the gate, which `tests/response/test_speaking.py` covers
as pure functions."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from structlog.testing import capture_logs

from engine.bootstrap import Container, build_container
from engine.channels.kafka.contract import parse_inbound
from engine.channels.kafka.delivery import (
    KafkaDelivery,
    find_context,
    find_inbound,
    identifier_runs,
    message_uuid,
    reply_language_choice,
    reply_language_for,
    space_identifiers,
    typed_in_latin,
)
from engine.channels.port import Delivered
from engine.conversation.plan import LanguageChange, Plan, Start
from engine.conversation.reading import Reading
from engine.conversation.turn_gateway import Accepted, GatewaySettings, InboundMessage, TurnGateway
from engine.conversation.understanding import TurnUnderstanding
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.ids import UuidV7Generator
from engine.domain.language import ReplyLanguage
from engine.domain.turn import TurnId
from engine.response.composer_types import Choice, OutboundMessage
from engine.response.outbox import ReplyWriter
from engine.response.speaking import (
    MenuFrames,
    Refused,
    Segment,
    SpeakRequest,
    Spoken,
    load_speaking_profile,
)
from tests.conftest import make_settings

USER = "11111111-2222-4333-8444-555566667777"
SESSION = "99999999-8888-4777-8666-555544443333"
CHANNELS = {"WHATSAPP": "whatsapp", "VOICE": "voice", "WEB": "webchat"}
FRAMES = load_speaking_profile(Path("config/conversation/speaking.yaml")).menu
AT = datetime(2026, 12, 18, tzinfo=UTC)


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, bytes, Mapping[str, bytes]]] = []

    async def send(
        self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
    ) -> None:
        self.sent.append((topic, key, value, headers))

    async def stop(self) -> None: ...

    def bodies(self) -> list[dict[str, object]]:
        return [json.loads(value) for _, _, value, _ in self.sent]


def tagged(request: SpeakRequest, segment: Segment) -> str | None:
    return f"[{request.language}] {segment.text}"


class WrittenSpeaker:
    """A `ReplySpeaker` whose texts the test writes; it records what it was asked."""

    def __init__(
        self,
        say: Callable[[SpeakRequest, Segment], str | None] = tagged,
        *,
        gate: asyncio.Event | None = None,
        error: Exception | None = None,
        reason: str = "length",
        retry: str | None = None,
        memo: frozenset[str] = frozenset(),
        echoed: frozenset[str] = frozenset(),
    ) -> None:
        self.requests: list[SpeakRequest] = []
        self._say = say
        self._gate = gate
        self._error = error
        self._reason = reason
        self._retry = retry
        self._memo = memo
        self._echoed = echoed
        """Source texts reported as answered from the memo."""

    async def speak(self, request: SpeakRequest) -> Spoken:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._gate is not None:
            await self._gate.wait()
        said = {segment.id: self._say(request, segment) for segment in request.segments}
        return Spoken(
            texts={key: text for key, text in said.items() if text is not None},
            memo_hits=frozenset(s.id for s in request.segments if s.text in self._memo),
            echoed=frozenset(s.id for s in request.segments if s.text in self._echoed),
            refused=tuple(
                Refused(segment.id, segment.kind, self._reason)
                for segment in request.segments
                if said[segment.id] is None
            ),
            calls=2 if self._retry else 1,
            retry=self._retry,
            timed_out=self._reason == "deadline",
        )

    async def aclose(self) -> None: ...

    def texts(self) -> list[str]:
        return [segment.text for request in self.requests for segment in request.segments]


@pytest.fixture
async def container(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    built = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    yield built
    await built.aclose()


async def accept(
    container: Container,
    channel: str = "VOICE",
    *,
    text: str = "hi",
    effective: str | None = None,
    message: int = 1,
    reading: str | None = None,
) -> Accepted:
    body: dict[str, object] = {
        "messageId": str(UUID(int=message)),
        "userId": USER,
        "channel": channel,
        "address": "sess" if channel == "WEB" else "915550000001",
        "content": {"type": "TEXT", "text": text},
        "sessionId": SESSION,
        "mobileNumber": "915550000001",
        "callId": "voice-room-1" if channel == "VOICE" else None,
    }
    if effective is not None:
        body["effectiveLanguage"] = effective
    headers = {"eventType": b"message.inbound", "eventId": b"e1", "correlationId": b"c1"}
    parsed = parse_inbound(json.dumps(body).encode(), headers, CHANNELS)
    assert isinstance(parsed, InboundMessage)
    gateway = TurnGateway(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        settings=GatewaySettings(
            tenant_id=container.settings.runtime.tenant_id,
            lease_ttl=timedelta(seconds=30),
            coalesce_window=timedelta(seconds=1),
        ),
    )
    accepted = await gateway.accept(parsed)
    if reading is not None:
        async with container.uow_factory() as uow:
            await uow.turns.mark_processed(
                accepted.turn.turn_id,
                now=container.clock.now(),
                understanding=TurnUnderstanding(
                    source="model", reading=Reading(language=reading)
                ).stored(),
            )
            await uow.commit()
    return accepted


def delivery(
    container: Container,
    producer: FakeProducer,
    speaker: WrittenSpeaker | None,
    *,
    spoken: bool = True,
    frames: Mapping[str, MenuFrames] | None = FRAMES,
) -> KafkaDelivery:
    return KafkaDelivery(
        name="voice" if spoken else "whatsapp",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=spoken,
        speaker=speaker,
        menu_frames=frames,
    )


async def send(
    channel: KafkaDelivery, accepted: Accepted, *messages: OutboundMessage
) -> list[OutboundMessage]:
    keyed = [
        message.model_copy(
            update={"delivery_key": message.delivery_key or f"{accepted.turn.turn_id}:{index}"}
        )
        for index, message in enumerate(messages)
    ]
    conversation_id = accepted.conversation.conversation_id
    await channel.prepare([(conversation_id, message) for message in keyed])
    for message in keyed:
        assert isinstance(await channel.deliver(conversation_id, message), Delivered)
    return keyed


def choices(*labels: str) -> tuple[Choice, ...]:
    return tuple(Choice(label=label, payload=f"p{i}") for i, label in enumerate(labels))


# --- the setting off, and English on a chat ----------------------------------------------------


async def test_english_on_a_chat_sends_the_source_bytes_and_calls_no_speaker(
    container: Container,
) -> None:
    accepted = await accept(container, "WHATSAPP", reading="en")
    message = OutboundMessage(text="Pick one", choices=choices("Pay", "View"))
    plain, speaking = FakeProducer(), FakeProducer()
    speaker = WrittenSpeaker()
    await send(delivery(container, plain, None, spoken=False), accepted, message)
    await send(delivery(container, speaking, speaker, spoken=False), accepted, message)
    assert speaker.requests == []
    assert [record[2:] for record in speaking.sent] == [record[2:] for record in plain.sent]


async def test_without_a_speaker_a_phone_reply_has_no_voice_language(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    await send(delivery(container, producer, None), accepted, OutboundMessage(text="Hello."))
    (body,) = producer.bodies()
    assert "voice" not in body
    assert body["content"] == {"type": "TEXT", "text": "Hello.", "options": []}


# --- a phone call ------------------------------------------------------------------------------


async def test_a_phone_reply_is_spoken_in_the_calls_language_with_its_voice(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: "**ঠিক আছে।**  দেখছি।")
    (message,) = await send(
        delivery(container, producer, speaker), accepted, OutboundMessage(text="Okay, checking.")
    )
    (request,) = speaker.requests
    assert (request.language, request.spoken) == ("bn", True)
    assert request.conversation_id == accepted.conversation.conversation_id
    assert request.turn_id == accepted.turn.turn_id
    (body,) = producer.bodies()
    # The accepted text goes through the voice clean-up again (markup, spacing).
    assert body["content"]["text"] == "ঠিক আছে। দেখছি।"  # type: ignore[index]
    assert body["voice"] == {"language": "bn-IN"}
    assert body["messageId"] == str(message_uuid(message.delivery_key or "", 0))


async def test_a_new_caller_with_no_language_anywhere_gets_bengali(container: Container) -> None:
    accepted = await accept(container, text="12345")
    speaker = WrittenSpeaker()
    await send(delivery(container, FakeProducer(), speaker), accepted, OutboundMessage(text="Hi."))
    assert speaker.requests[0].language == "bn"


async def test_speaking_preserves_transfer_on_the_whole_handoff_reply(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    speaker = WrittenSpeaker(lambda r, s: "দলের সঙ্গে যোগাযোগ করিয়ে দিচ্ছি।")
    await send(
        delivery(container, producer, speaker),
        accepted,
        OutboundMessage(
            text="Connecting you to our team.",
            voice_transfer_to="support_line",
            voice_transfer_turn_id=accepted.turn.turn_id,
        ).model_copy(update={"choices": choices("Extra choice"), "digits": 6, "end_call": True}),
    )

    (segment,) = speaker.requests[0].segments
    assert segment.text == "Connecting you to our team."
    (body,) = producer.bodies()
    assert body["voice"] == {"language": "bn-IN", "transferTo": "support_line"}
    assert body["content"] == {
        "type": "TEXT",
        "text": "দলের সঙ্গে যোগাযোগ করিয়ে দিচ্ছি।",
        "options": [],
    }


async def test_an_async_voice_reply_uses_the_current_language_of_its_call(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn", message=1)
    await accept(container, effective="hi", message=2)
    producer = FakeProducer()
    speaker = WrittenSpeaker(lambda r, s: "अभी भी जाँच चल रही है।")
    channel = delivery(container, producer, speaker)
    conversation_id = accepted.conversation.conversation_id
    message = OutboundMessage(
        text="Still checking.",
        delivery_key="timer:0",
        voice_reply_turn_id=accepted.turn.turn_id,
        asynchronous_voice_reply=True,
    )

    await channel.prepare([(conversation_id, message)])
    assert isinstance(await channel.deliver(conversation_id, message), Delivered)

    (request,) = speaker.requests
    assert (request.language, request.turn_id) == ("hi", accepted.turn.turn_id)
    (body,) = producer.bodies()
    assert body["inReplyTo"] == str(UUID(int=1))
    assert body["voice"] == {"language": "hi-IN"}


async def test_a_fallback_is_the_english_source_in_the_english_voice_and_is_not_retried(
    container: Container,
) -> None:
    accepted = await accept(container, effective="hi")
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: None)
    channel = delivery(container, producer, speaker)
    message = OutboundMessage(text="Your number is 55501234567.", end_call=True)
    (keyed,) = await send(channel, accepted, message)
    await channel.prepare([(accepted.conversation.conversation_id, keyed)])
    assert len(speaker.requests) == 1
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Your number is 5 5 5 0 1 2 3 4 5 6 7."  # type: ignore[index]
    assert body["voice"] == {"endCall": True, "language": "en-IN"}


async def test_a_speaker_that_raises_never_breaks_delivery(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker(error=RuntimeError("bug"))
    await send(delivery(container, producer, speaker), accepted, OutboundMessage(text="Hello."))
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Hello."  # type: ignore[index]
    assert body["voice"] == {"language": "en-IN"}


async def test_a_reply_that_was_never_prepared_goes_out_as_the_source(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    channel = delivery(container, producer, WrittenSpeaker())
    message = OutboundMessage(text="Hello.", delivery_key=f"{accepted.turn.turn_id}:0")
    await channel.deliver(accepted.conversation.conversation_id, message)
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Hello."  # type: ignore[index]
    assert body["voice"] == {"language": "en-IN"}


async def test_the_phone_menu_is_put_together_in_code_with_the_keys_in_order(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    said = {"Pick one.": "একটা বাছুন।", "Pay": "জমা", "View": "দেখুন", "Help": "সাহায্য"}
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: said[s.text])
    message = OutboundMessage(text="Pick one.", choices=choices("Pay", "View", "Help"))
    await send(delivery(container, producer, speaker), accepted, message)
    (request,) = speaker.requests
    assert [(s.text, s.kind) for s in request.segments] == [
        ("Pick one.", "text"),
        ("Pay", "label"),
        ("View", "label"),
        ("Help", "label"),
    ]
    (body,) = producer.bodies()
    content = body["content"]
    assert isinstance(content, dict)
    assert content["text"] == ("একটা বাছুন। জমা-এর জন্য 1 টিপুন, দেখুন-এর জন্য 2 টিপুন, সাহায্য-এর জন্য 3 টিপুন।")
    # Ids and titles are the source's: key N always picks options[N-1].
    assert content["options"] == [
        {"id": "p0", "title": "Pay"},
        {"id": "p1", "title": "View"},
        {"id": "p2", "title": "Help"},
    ]
    assert body["voice"] == {"language": "bn-IN"}


async def test_one_failed_label_keeps_the_whole_english_menu(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    speaker = WrittenSpeaker(lambda r, s: None if s.text == "View" else f"বাংলা {s.text}")
    message = OutboundMessage(text="Pick one.", choices=choices("Pay", "View"))
    await send(delivery(container, producer, speaker), accepted, message)
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Pick one. Say or press 1 for Pay, 2 for View."  # type: ignore[index]
    assert body["voice"] == {"language": "en-IN"}


async def test_a_language_without_menu_frames_keeps_the_english_menu(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker()
    message = OutboundMessage(text="Pick one.", choices=choices("Pay", "View"))
    await send(delivery(container, producer, speaker, frames=None), accepted, message)
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Pick one. Say or press 1 for Pay, 2 for View."  # type: ignore[index]
    assert body["voice"] == {"language": "en-IN"}


async def test_more_than_nine_options_name_the_rest_and_a_menu_alone_gets_the_choose_line(
    container: Container,
) -> None:
    accepted = await accept(container, effective="hi")
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: f"विकल्प{s.text}")
    labels = [chr(ord("A") + index) for index in range(10)]
    await send(
        delivery(container, producer, speaker),
        accepted,
        OutboundMessage(text="", choices=choices(*labels)),
    )
    (body,) = producer.bodies()
    text = body["content"]["text"]  # type: ignore[index]
    assert text.startswith("कृपया कोई एक चुनिए। विकल्पA के लिए 1 दबाएँ, ")
    assert text.endswith("विकल्पI के लिए 9 दबाएँ। या बोलिए, विकल्पJ।")
    assert len(body["content"]["options"]) == 9  # type: ignore[index]


async def test_a_number_question_keeps_its_keypad_instruction_and_gets_the_hint_from_the_frames(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: "আপনার number-টা বলুন।")
    message = OutboundMessage(text="Tell me your number.", digits=11)
    await send(delivery(container, producer, speaker), accepted, message)
    assert speaker.texts() == ["Tell me your number."]
    (body,) = producer.bodies()
    assert body["content"]["text"] == (  # type: ignore[index]
        "আপনার number-টা বলুন। " + FRAMES["bn"].keypad_hint
    )
    assert body["voice"] == {"collectDigits": {"maxDigits": 11}, "language": "bn-IN"}


async def test_english_on_a_phone_call_is_still_said_by_the_speaker(container: Container) -> None:
    accepted = await accept(container, effective="en")
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: "Okay, one moment.")
    await send(
        delivery(container, producer, speaker), accepted, OutboundMessage(text="Please wait.")
    )
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Okay, one moment."  # type: ignore[index]
    assert body["voice"] == {"language": "en-IN"}


async def test_identifiers_are_spaced_in_the_restated_text_and_amounts_are_not(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    speaker = WrittenSpeaker(lambda r, s: "complaint 9876543 নেওয়া হয়েছে, 1234567 টাকা বাকি।")
    message = OutboundMessage(text="Complaint 9876543 is registered. Rs. 1234567 is due.")
    await send(delivery(container, producer, speaker), accepted, message)
    (body,) = producer.bodies()
    assert body["content"]["text"] == (  # type: ignore[index]
        "complaint 9 8 7 6 5 4 3 নেওয়া হয়েছে, 1234567 টাকা বাকি।"
    )


def test_identifier_runs_are_decided_on_the_source_text() -> None:
    source = "Number 55501234567, Rs. 1234567, ₹7654321, 12,34,567.50, 9999999 rupees, ID AB1234567"
    assert identifier_runs(source, 7) == {"55501234567"}
    assert identifier_runs("Call 5550000001.", 7) == {"5550000001"}
    assert identifier_runs("Code 123456", 7) == frozenset()
    assert space_identifiers("Pay 1234567 rupees", "1234567 টাকা দিন", 7) == "1234567 টাকা দিন"
    assert space_identifiers("Number 1234567.", "number 1234567।", 7) == "number 1 2 3 4 5 6 7।"


# --- shared preparation ------------------------------------------------------------------------


async def test_two_passes_that_see_the_same_reply_share_one_preparation(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    gate = asyncio.Event()
    producer, speaker = FakeProducer(), WrittenSpeaker(gate=gate)
    channel = delivery(container, producer, speaker)
    message = OutboundMessage(text="Hello.", delivery_key=f"{accepted.turn.turn_id}:0")
    replies = [(accepted.conversation.conversation_id, message)]
    first = asyncio.create_task(channel.prepare(replies))
    second = asyncio.create_task(channel.prepare(replies))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not first.done()
    assert not second.done()
    gate.set()
    await asyncio.gather(first, second)
    assert len(speaker.requests) == 1
    await channel.deliver(accepted.conversation.conversation_id, message)
    assert producer.bodies()[0]["content"]["text"] == "[bn] Hello."  # type: ignore[index]


async def test_the_replies_of_one_conversation_go_in_one_request(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker()
    await send(
        delivery(container, producer, speaker),
        accepted,
        OutboundMessage(text="First."),
        OutboundMessage(text="Second."),
    )
    (request,) = speaker.requests
    assert [segment.text for segment in request.segments] == ["First.", "Second."]
    assert [body["content"]["text"] for body in producer.bodies()] == [  # type: ignore[index]
        "[bn] First.",
        "[bn] Second.",
    ]


# --- the reply language ------------------------------------------------------------------------


async def test_an_accepted_language_change_applies_to_every_message_of_its_turn(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker()
    await send(
        delivery(container, producer, speaker),
        accepted,
        OutboundMessage(text="From now on I'll reply in Hindi.", reply_language="hi"),
        OutboundMessage(text="What is your number?"),
    )
    assert [request.language for request in speaker.requests] == ["hi"]
    bodies = producer.bodies()
    assert [body["voice"] for body in bodies] == [{"language": "hi-IN"}] * 2
    assert bodies[0]["replyLanguage"] == "hi"
    assert "replyLanguage" not in bodies[1]


def turn(
    direction: TurnDirection,
    *,
    id: int = 1,
    text: str | None = None,
    read: str | None = None,
    effective: str | None = None,
    explicit: str | None = None,
) -> TurnRecord:
    content: dict[str, object]
    if direction is TurnDirection.OUT:
        content = {"message": {"text": "reply", "reply_language": explicit}}
    else:
        meta: dict[str, object] = {"userId": USER, "channel": "WEB"}
        if effective is not None:
            meta["effectiveLanguage"] = effective
        content = {"text": text, "button": None, "meta": meta}
    understanding = (
        None
        if read is None
        else TurnUnderstanding(source="model", reading=Reading(language=read)).stored()
    )
    return TurnRecord(
        turn_id=TurnId(UUID(int=id)),
        tenant_id="t",
        conversation_id=ConversationId(UUID(int=2)),
        channel="webchat",
        direction=direction,
        content=content,  # type: ignore[arg-type]
        created_at=AT,
        understanding=understanding,
    )


def language(
    message: OutboundMessage,
    inbound: TurnRecord | None,
    recent: list[TurnRecord],
    *,
    named: bool = True,
    turn_language: str | None = None,
) -> str:
    return reply_language_for(
        message,
        turn_language=turn_language,  # type: ignore[arg-type]
        inbound=inbound,
        named=named,
        recent=recent,
        default="bn",
    )


PLAIN = OutboundMessage(text="reply")


def choice(inbound: TurnRecord, recent: list[TurnRecord]) -> tuple[str, str]:
    return reply_language_choice(
        PLAIN, turn_language=None, inbound=inbound, named=True, recent=recent, default="bn"
    )


def test_the_reply_language_order() -> None:
    hindi = turn(TurnDirection.IN, text="चालान दिखाओ", read="hi", effective="en")
    chose_bengali = turn(TurnDirection.OUT, explicit="bn")
    # The message's own accepted change, then the turn's, then the channel's language.
    assert language(PLAIN.model_copy(update={"reply_language": "en"}), hindi, []) == "en"
    assert language(PLAIN, hindi, [chose_bengali], turn_language="hi") == "hi"
    assert language(PLAIN, hindi, [chose_bengali]) == "en"
    # No channel language: the language asked for by name, then what the conversation settled
    # on, then the default.
    spoke_hindi = turn(TurnDirection.IN, id=2, text="चालान दिखाओ", read="hi")
    assert language(PLAIN, spoke_hindi, [spoke_hindi, chose_bengali]) == "bn"
    assert language(PLAIN, spoke_hindi, [spoke_hindi]) == "hi"
    assert language(PLAIN, turn(TurnDirection.IN, text="hello"), []) == "bn"


def test_a_change_accepted_in_this_turn_beats_the_channels_language_on_a_later_pass() -> None:
    asked = turn(TurnDirection.IN, id=5, text="हिंदी में बोलिए", effective="bn")
    accepting = turn(TurnDirection.OUT, id=6, explicit="hi")
    assert language(PLAIN, asked, [accepting, asked]) == "hi"
    # An older choice does not: the channel's language of this turn is newer than it.
    assert language(PLAIN, asked, [asked, accepting]) == "bn"


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("my account", "en"),
        ("what is my invoice amount", "en"),
        ("mera usage itna high kyu hai", "hi"),
        ("मेरा चालान ज्यादा आ रहा है", "hi"),
        ("ok", None),
    ],
)
def test_a_language_asked_for_by_name_holds_whatever_the_customer_writes(
    text: str, read: str | None
) -> None:
    """ "talk in Bengali" stays Bengali."""
    chose_bengali = turn(TurnDirection.OUT, id=1, explicit="bn")
    message = turn(TurnDirection.IN, id=2, text=text, read=read)
    assert choice(message, [message, chose_bengali]) == ("bn", "explicit_earlier")


def test_only_another_request_moves_a_language_asked_for_by_name() -> None:
    chose_bengali = turn(TurnDirection.OUT, id=1, explicit="bn")
    hinglish = turn(TurnDirection.IN, id=2, text="mere ghar ki light nahi hai", read="hi")
    chose_english = turn(TurnDirection.OUT, id=3, explicit="en")
    bengali = turn(TurnDirection.IN, id=4, text="আমার চালান দেখান", read="bn")
    recent = [bengali, chose_english, hinglish, chose_bengali]
    assert choice(bengali, recent) == ("en", "explicit_earlier")


def test_the_language_kept_with_the_conversation_outlives_its_recent_turns() -> None:
    english = turn(TurnDirection.IN, id=2, text="what is my invoice amount", read="en")
    assert reply_language_choice(
        PLAIN,
        turn_language=None,
        inbound=english,
        named=True,
        recent=[english],
        default="bn",
        held="hi",
    ) == ("hi", "explicit_earlier")


def test_a_runs_own_message_follows_a_change_accepted_since_the_latest_message() -> None:
    """A run's own message names no turn. A change accepted after the latest message is
    newer than the language kept with the conversation and than the channel's."""
    asked = turn(TurnDirection.IN, id=5, text="explain it, and talk in Bengali", effective="hi")
    accepting = turn(TurnDirection.OUT, id=6, explicit="bn")

    def unnamed(recent: list[TurnRecord]) -> tuple[str, str]:
        return reply_language_choice(
            PLAIN,
            turn_language=None,
            inbound=asked,
            named=False,
            recent=recent,
            default="bn",
            held="en",
        )

    assert unnamed([accepting, asked]) == ("bn", "explicit_turn")
    assert unnamed([asked, accepting]) == ("hi", "channel")


def test_a_change_accepted_in_a_turn_still_running_wins_over_the_language_kept() -> None:
    """The language kept with the conversation is saved when the turn that accepted it ends.
    A message that arrives before that must not send the run's own message back to the
    language kept before."""
    chose_bn = turn(TurnDirection.OUT, id=2, explicit="bn")
    asked = turn(TurnDirection.IN, id=5, text="talk in English and show it")
    accepting = turn(TurnDirection.OUT, id=6, explicit="en")
    waiting = turn(TurnDirection.IN, id=7, text="hello?")

    def unnamed(recent: list[TurnRecord], held: ReplyLanguage) -> tuple[str, str]:
        return reply_language_choice(
            PLAIN,
            turn_language=None,
            inbound=waiting,
            named=False,
            recent=recent,
            default="bn",
            held=held,
        )

    assert unnamed([waiting, accepting, asked, chose_bn], "bn") == ("en", "explicit_earlier")
    assert unnamed([waiting, accepting, asked, chose_bn], "en") == ("en", "explicit_earlier")
    assert unnamed([waiting], "en") == ("en", "explicit_earlier")


async def test_the_language_kept_with_the_conversation_is_read_when_a_reply_is_prepared(
    container: Container,
) -> None:
    """No recent turn chose English; the stored conversation state does."""
    accepted = await accept(container, "WHATSAPP", text="আমার চালান দেখান", reading="bn")
    cid = accepted.conversation.conversation_id
    later = container.clock.now() + timedelta(hours=1)  # the turn's own lease has run out
    async with container.uow_factory() as uow:
        leased = await uow.conversation_states.acquire_lease(
            cid, owner="test", until=later + timedelta(minutes=1), now=later
        )
        assert leased is not None
        await uow.conversation_states.save(
            cid,
            leased.state.model_copy(update={"reply_language": "en"}),
            expected_version=leased.version,
            owner="test",
            now=later,
        )
        await uow.commit()
    producer, speaker = FakeProducer(), WrittenSpeaker()
    await send(
        delivery(container, producer, speaker, spoken=False),
        accepted,
        OutboundMessage(text="Here is your account."),
    )
    (body,) = producer.bodies()
    assert body["content"]["text"] == "Here is your account."  # type: ignore[index]
    assert speaker.requests == []


def test_a_typed_message_the_model_read_no_language_in_is_told_by_its_letters() -> None:
    """Bengali is the default only when nothing says otherwise."""
    hindi = turn(TurnDirection.IN, text="मेरा चालान दिखाओ")
    assert choice(hindi, [hindi]) == ("bn", "default")  # a tap: the title is our wording
    typed = replace(hindi, understanding={"version": 2, "source": "none"})
    assert choice(typed, [typed]) == ("hi", "detected")
    latin = replace(typed, content={**typed.content, "text": "what is an invoice"})
    assert choice(latin, [latin]) == ("bn", "default")


def test_a_short_or_unread_message_never_flips_a_settled_conversation() -> None:
    english = turn(TurnDirection.IN, id=1, text="I want to visit a data centre", read="en")
    # A tap or a matched option carries no reading.
    tap = turn(TurnDirection.IN, id=2, text="Pay invoice by wire")
    assert choice(tap, [tap, english]) == ("en", "detected_earlier")
    # One or two Latin words read as another language are too little to move it.
    word = turn(TurnDirection.IN, id=3, text="thik ache", read="bn")
    assert choice(word, [word, tap, english]) == ("en", "kept")
    # A sentence, or the language's own letters, moves it.
    sentence = turn(TurnDirection.IN, id=4, text="amar invoice ta dekhte chai", read="bn")
    assert choice(sentence, [sentence, word, tap, english]) == ("bn", "detected")
    script = turn(TurnDirection.IN, id=5, text="हाँ", read="hi")
    assert choice(script, [script, sentence, word, tap, english]) == ("hi", "detected")
    # And it stays there for the short English word that follows.
    ok = turn(TurnDirection.IN, id=6, text="ok", read="en")
    assert choice(ok, [ok, script, sentence, word, tap, english]) == ("hi", "kept")


def test_the_first_language_read_starts_the_conversation_even_when_short() -> None:
    hello = turn(TurnDirection.IN, id=1, text="hello", read="en")
    assert choice(hello, [hello]) == ("en", "detected")
    tap = turn(TurnDirection.IN, id=1, text="Pay invoice")
    assert choice(tap, [tap]) == ("bn", "default")


def test_turns_newer_than_the_answered_message_do_not_count() -> None:
    bengali = turn(TurnDirection.IN, id=1, text="আমার চালান দেখান", read="bn")
    newer = turn(TurnDirection.IN, id=2, text="please show it in English now", read="en")
    assert choice(bengali, [newer, bengali]) == ("bn", "detected")


def test_a_message_without_letters_never_changes_the_language() -> None:
    number = turn(TurnDirection.IN, text="5550 1234567", read="en")
    earlier = turn(TurnDirection.IN, text="আমার চালান", read="bn")
    assert language(PLAIN, number, [number, earlier]) == "bn"
    assert language(PLAIN, number, [number]) == "bn"
    assert (
        language(PLAIN, number, [number, turn(TurnDirection.IN, text="invoice", read="hi")]) == "hi"
    )


def test_a_background_reply_uses_the_most_recent_language_read() -> None:
    latest = turn(TurnDirection.IN, text="ठीक है", read="hi")
    assert language(PLAIN, latest, [latest], named=False) == "hi"
    unsupported = turn(TurnDirection.IN, text="vanakkam", read="ta")
    assert language(PLAIN, unsupported, [unsupported], named=False) == "bn"


def test_a_language_we_do_not_speak_beside_a_request_never_moves_the_reply_language() -> None:
    """The message asked for a language we do not speak and for something else
    (the plan starts the request and carries the refused change). Neither the language the
    model read from that message nor its letters become the reply language."""
    earlier = turn(TurnDirection.IN, id=1, text="আমার চালান", read="bn")
    refused = Plan(rule="request.now", action=Start(intent="pay"), language=LanguageChange())
    for text, read in (
        ("pay my invoice, and talk in Spanish", "en"),
        ("चालान भरना है, स्पेनिश में", None),
    ):
        understanding = TurnUnderstanding(
            source="model", reading=Reading(language=read), plan=refused
        )
        asked = replace(
            turn(TurnDirection.IN, id=2, text=text), understanding=understanding.stored()
        )
        assert language(PLAIN, asked, [asked, earlier]) == "bn"
        served = understanding.model_copy(
            update={"plan": Plan(rule="request.now", action=Start(intent="pay"))}
        )
        plain = replace(asked, understanding=served.stored())
        assert language(PLAIN, plain, [plain, earlier]) == ("en" if read else "hi")


async def test_a_chat_follows_the_language_read_from_the_conversation(container: Container) -> None:
    accepted = await accept(container, "WHATSAPP", text="আমার চালান দেখান", reading="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker()
    await send(
        delivery(container, producer, speaker, spoken=False),
        accepted,
        OutboundMessage(text="Here is your account."),
    )
    (body,) = producer.bodies()
    assert body["content"]["text"] == "[bn] Here is your account."  # type: ignore[index]
    assert "voice" not in body
    assert body["customerLanguage"] == "bn"


# --- a chat's buttons and rows -----------------------------------------------------------------


async def test_chat_titles_and_descriptions_are_said_and_ids_stay(container: Container) -> None:
    accepted = await accept(container, "WHATSAPP", text="नमस्ते जी", reading="hi")
    said = {
        "Pick": "चुनिए",
        "Pay the full amount now": "पूरा भुगतान",
        "View": "देखिए",
        "Pay today": "आज भुगतान",
        "See details": "विवरण",
        "Later": "बाद में",
        "Other": "अन्य",
    }
    producer, speaker = FakeProducer(), WrittenSpeaker(lambda r, s: said[s.text])
    options = (
        Choice(label="Pay the full amount now", payload="p0", description="Pay today"),
        Choice(label="View", payload="p1", description="See details"),
        Choice(label="Later", payload="p2"),
        Choice(label="Other", payload="p3"),
    )
    await send(
        delivery(container, producer, speaker, spoken=False),
        accepted,
        OutboundMessage(text="Pick", choices=options),
    )
    (request,) = speaker.requests
    by_text = {segment.text: segment for segment in request.segments}
    assert (by_text["Pick"].kind, by_text["Pick"].max_chars) == ("text", 1024)
    assert (by_text["View"].kind, by_text["View"].max_chars) == ("label", 24)
    assert (by_text["Pay today"].kind, by_text["Pay today"].max_chars) == ("description", 72)
    (body,) = producer.bodies()
    content = body["content"]
    assert isinstance(content, dict)
    assert content["text"] == "चुनिए"
    assert content["options"] == [
        {"id": "p0", "title": "पूरा भुगतान", "description": "आज भुगतान"},
        {"id": "p1", "title": "देखिए", "description": "विवरण"},
        {"id": "p2", "title": "बाद में"},
        {"id": "p3", "title": "अन्य"},
    ]


async def test_a_long_chat_reply_keeps_its_number_of_records(container: Container) -> None:
    accepted = await accept(container, "WHATSAPP", text="আমার চালান", reading="bn")
    text = "word " * 400
    message = OutboundMessage(text=text, choices=choices("Pay", "View"))
    plain, speaking = FakeProducer(), FakeProducer()
    await send(delivery(container, plain, None, spoken=False), accepted, message)
    await send(delivery(container, speaking, WrittenSpeaker(), spoken=False), accepted, message)
    assert [body["messageId"] for body in speaking.bodies()] == [
        body["messageId"] for body in plain.bodies()
    ]
    assert speaking.bodies()[-1]["content"]["text"] == "[bn] Please choose one:"  # type: ignore[index]


# --- the inbound lookup ------------------------------------------------------------------------


async def test_find_inbound_keeps_its_two_values_and_find_context_adds_the_recent_turns(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    conversation_id = accepted.conversation.conversation_id
    writer = ReplyWriter(
        clock=container.clock, ids=container.ids, tenant_id=container.settings.runtime.tenant_id
    )
    async with container.uow_factory() as uow:
        await writer.write(
            uow,
            conversation_id=conversation_id,
            channel="voice",
            messages=[OutboundMessage(text="Hello.")],
            dedupe_prefix=str(accepted.turn.turn_id),
        )
        await uow.commit()
    async with container.uow_factory() as uow:
        named = await find_inbound(uow, conversation_id, f"{accepted.turn.turn_id}:0")
        latest = await find_inbound(uow, conversation_id, "traversal:3:0")
        inbound, was_named, recent = await find_context(
            uow, conversation_id, f"{accepted.turn.turn_id}:0"
        )
    assert (named[0] and named[0].turn_id, named[1]) == (accepted.turn.turn_id, True)
    assert (latest[0] and latest[0].turn_id, latest[1]) == (accepted.turn.turn_id, False)
    assert (inbound and inbound.turn_id, was_named) == (accepted.turn.turn_id, True)
    assert [t.direction for t in recent] == [TurnDirection.OUT, TurnDirection.IN]


async def test_a_reply_with_nothing_to_say_on_a_call_is_prepared_without_a_request(
    container: Container,
) -> None:
    accepted = await accept(container, effective="bn")
    producer, speaker = FakeProducer(), WrittenSpeaker()
    channel = delivery(container, producer, speaker)
    await send(channel, accepted, OutboundMessage(text="**"), OutboundMessage(text="Hello."))
    assert speaker.texts() == ["Hello."]
    assert [body["content"]["text"] for body in producer.bodies()] == ["[bn] Hello."]  # type: ignore[index]


# --- Latin letters mirrored on chat ------------------------------------------------------


def test_hindi_typed_in_latin_letters_is_mirrored() -> None:
    asked = turn(TurnDirection.IN, id=5, text="hello, mere server par GPU ka problem h", read="hi")
    assert typed_in_latin("hi", asked, True, [asked])
    assert not typed_in_latin("bn", asked, True, [asked])
    assert not typed_in_latin("en", asked, True, [asked])


def test_hindi_typed_in_devanagari_keeps_devanagari() -> None:
    asked = turn(TurnDirection.IN, id=5, text="मेरे server पर GPU का problem है", read="hi")
    assert not typed_in_latin("hi", asked, True, [asked])


def test_a_typed_number_does_not_change_the_script() -> None:
    number = turn(TurnDirection.IN, id=6, text="55501234567")
    earlier = turn(TurnDirection.IN, id=5, text="mera invoice kitna hai", read="hi")
    assert typed_in_latin("hi", number, True, [number, earlier])
    later = turn(TurnDirection.IN, id=7, text="मेरा चालान कितना है", read="hi")
    assert not typed_in_latin("hi", later, True, [later, number, earlier])


def test_a_language_nobody_typed_keeps_its_own_script() -> None:
    english = turn(TurnDirection.IN, id=5, text="please talk to me in Hindi", read="en")
    assert not typed_in_latin("hi", english, True, [english])
    assert not typed_in_latin("bn", None, False, [])


# --- a chat menu is all in one language --------------------------------------------


async def chat_menu(
    container: Container, speaker: WrittenSpeaker, *, text: str = "नमस्ते जी", reading: str = "hi"
) -> tuple[dict[str, object], list[dict[str, Any]]]:
    """Send one chat reply with a four-row menu; its wire body and the `speaking.*` logs."""
    accepted = await accept(container, "WHATSAPP", text=text, reading=reading)
    options = (
        Choice(label="Pay now", payload="p0", description="Pay today"),
        Choice(label="View", payload="p1"),
        Choice(label="Later", payload="p2"),
        Choice(label="Other", payload="p3"),
    )
    producer = FakeProducer()
    with capture_logs() as logs:
        await send(
            delivery(container, producer, speaker, spoken=False),
            accepted,
            OutboundMessage(text="Pick", choices=options),
        )
    (body,) = producer.bodies()
    return body, [dict(entry) for entry in logs if entry["event"].startswith("speaking.")]


async def test_one_refused_label_keeps_the_whole_chat_menu_in_the_source_language(
    container: Container,
) -> None:
    speaker = WrittenSpeaker(lambda r, s: None if s.text == "View" else f"हिंदी {s.text}")
    body, logs = await chat_menu(container, speaker)
    content = body["content"]
    assert isinstance(content, dict)
    # The text stays said; every title and description is the source again.
    assert content["text"] == "हिंदी Pick"
    assert content["options"] == [
        {"id": "p0", "title": "Pay now", "description": "Pay today"},
        {"id": "p1", "title": "View"},
        {"id": "p2", "title": "Later"},
        {"id": "p3", "title": "Other"},
    ]
    assert body["saidLanguage"] == "hi"
    (fallback,) = [entry for entry in logs if entry["event"] == "speaking.menu_fallback"]
    assert (fallback["options"], fallback["unsaid"], fallback["language"]) == (4, 1, "hi")
    (reply,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert (reply["outcome"], reply["menu_fallback"]) == ("partial", True)
    assert reply["refusals"] == ["label:length"]


async def test_a_refused_description_also_keeps_the_menu_in_the_source_language(
    container: Container,
) -> None:
    speaker = WrittenSpeaker(lambda r, s: None if s.text == "Pay today" else f"हिंदी {s.text}")
    body, _ = await chat_menu(container, speaker)
    assert [option["title"] for option in body["content"]["options"]] == [  # type: ignore[index]
        "Pay now",
        "View",
        "Later",
        "Other",
    ]


async def test_a_refused_text_keeps_its_said_menu_and_names_no_said_language(
    container: Container,
) -> None:
    speaker = WrittenSpeaker(lambda r, s: None if s.text == "Pick" else f"हिंदी {s.text}")
    body, logs = await chat_menu(container, speaker)
    content = body["content"]
    assert isinstance(content, dict)
    assert content["text"] == "Pick"
    assert [option["title"] for option in content["options"]] == [
        "हिंदी Pay now",
        "हिंदी View",
        "हिंदी Later",
        "हिंदी Other",
    ]
    assert "saidLanguage" not in body
    (reply,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert (reply["outcome"], reply["menu_fallback"]) == ("partial", False)


# --- the language a record's text was really said in, on the wire -------------------


async def test_a_said_chat_record_names_its_language_and_no_script(container: Container) -> None:
    body, _ = await chat_menu(container, WrittenSpeaker())
    assert body["saidLanguage"] == "hi"
    assert "saidScript" not in body


async def test_a_latin_letter_reply_is_marked_latin(container: Container) -> None:
    speaker = WrittenSpeaker(lambda r, s: f"roman {s.text}")
    body, logs = await chat_menu(container, speaker, text="mera invoice dikhao")
    assert speaker.requests[0].roman is True
    assert (body["saidLanguage"], body["saidScript"]) == ("hi", "latin")
    (reply,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert reply["roman"] is True


async def test_a_fallback_and_english_on_a_chat_name_no_said_language(
    container: Container,
) -> None:
    refused, _ = await chat_menu(container, WrittenSpeaker(lambda r, s: None))
    assert "saidLanguage" not in refused
    assert "saidScript" not in refused
    english, logs = await chat_menu(container, WrittenSpeaker(), text="hello there", reading="en")
    assert "saidLanguage" not in english
    (reply,) = logs
    assert (reply["outcome"], reply["cause"], reply["language"]) == (
        "source",
        "source_language",
        "en",
    )


async def test_without_a_speaker_no_record_names_a_said_language(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    with capture_logs() as logs:
        await send(delivery(container, producer, None), accepted, OutboundMessage(text="Hello."))
    (body,) = producer.bodies()
    assert "saidLanguage" not in body
    assert "saidScript" not in body
    (reply,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert (reply["outcome"], reply["cause"]) == ("disabled", "disabled")


async def test_a_phone_record_names_the_language_it_was_spoken_in(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    producer = FakeProducer()
    channel = delivery(container, producer, WrittenSpeaker(lambda r, s: "ঠিক আছে।"))
    await send(channel, accepted, OutboundMessage(text="Okay."))
    (body,) = producer.bodies()
    assert (body["saidLanguage"], body["voice"]) == ("bn", {"language": "bn-IN"})
    assert "saidScript" not in body

    english = await accept(container, effective="en", message=2)
    await send(
        delivery(container, producer, WrittenSpeaker(lambda r, s: "Okay then.")),
        english,
        OutboundMessage(text="Okay."),
    )
    assert producer.bodies()[-1]["saidLanguage"] == "en"

    fallen = await accept(container, effective="hi", message=3)
    await send(
        delivery(container, producer, WrittenSpeaker(lambda r, s: None)),
        fallen,
        OutboundMessage(text="Okay."),
    )
    last = producer.bodies()[-1]
    assert "saidLanguage" not in last
    assert last["voice"] == {"language": "en-IN"}


# --- one log event per prepared reply, with no text in it ---------------------------

REPLY_FIELDS = {
    "event",
    "log_level",
    "logger",
    "conversation_id",
    "channel",
    "channel_kind",
    "language",
    "language_source",
    "roman",
    "outcome",
    "cause",
    "segments_text",
    "segments_label",
    "segments_description",
    "labels_echoed",
    "accepted",
    "refused",
    "memo_hits",
    "refusals",
    "retry",
    "model_calls",
    "menu_fallback",
    "duration_ms",
}


async def test_a_spoken_reply_is_reported_with_its_counts_and_no_text(
    container: Container,
) -> None:
    speaker = WrittenSpeaker(retry="labels", memo=frozenset({"Pick", "View"}))
    body, logs = await chat_menu(container, speaker)
    (reply,) = logs
    assert set(reply) == REPLY_FIELDS
    assert reply["conversation_id"] == body["conversationId"]
    assert (reply["channel"], reply["channel_kind"]) == ("whatsapp", "chat")
    assert (reply["language"], reply["language_source"], reply["roman"]) == (
        "hi",
        "detected",
        False,
    )
    assert (reply["segments_text"], reply["segments_label"]) == (1, 4)
    assert (reply["segments_description"], reply["labels_echoed"]) == (1, 0)
    assert (reply["accepted"], reply["refused"], reply["memo_hits"]) == (6, 0, 2)
    assert (reply["outcome"], reply["retry"], reply["model_calls"]) == ("spoken", "labels", 2)
    assert (reply["refusals"], reply["menu_fallback"], reply["cause"]) == ([], False, None)
    assert isinstance(reply["duration_ms"], int)
    # No customer text and no reply text, source or said.
    logged = json.dumps(reply, ensure_ascii=False)
    for text in ("नमस्ते", "Pick", "Pay now", "Pay today", "[hi]"):
        assert text not in logged


async def test_the_outcome_tells_a_timeout_from_a_refusal_and_names_the_language_rule(
    container: Container,
) -> None:
    _, timed_out = await chat_menu(container, WrittenSpeaker(lambda r, s: None, reason="deadline"))
    (reply,) = [entry for entry in timed_out if entry["event"] == "speaking.reply"]
    assert (reply["outcome"], reply["accepted"], reply["refused"]) == ("timeout", 0, 6)
    assert set(reply["refusals"]) == {"text:deadline", "label:deadline", "description:deadline"}

    _, refused = await chat_menu(container, WrittenSpeaker(lambda r, s: None, reason="numbers"))
    (reply,) = [entry for entry in refused if entry["event"] == "speaking.reply"]
    assert reply["outcome"] == "source"

    accepted = await accept(container, effective="bn", message=9)
    with capture_logs() as logs:
        await send(
            delivery(container, FakeProducer(), WrittenSpeaker()),
            accepted,
            OutboundMessage(text="From now on I'll reply in Hindi.", reply_language="hi"),
            OutboundMessage(text="What is your number?"),
        )
    replies = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert [entry["language_source"] for entry in replies] == ["explicit", "explicit_turn"]
    assert [entry["channel_kind"] for entry in replies] == ["voice", "voice"]

    plain = await accept(container, text="12345", message=10)
    with capture_logs() as logs:
        await send(
            delivery(container, FakeProducer(), WrittenSpeaker()),
            plain,
            OutboundMessage(text="Hi."),
        )
    # A new caller who typed only a number: no language anywhere, so the default.
    (first,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert (first["language"], first["language_source"]) == ("bn", "default")


async def test_a_failed_preparation_is_reported_per_reply(container: Container) -> None:
    accepted = await accept(container, effective="bn")
    with capture_logs() as logs:
        await send(
            delivery(container, FakeProducer(), WrittenSpeaker(error=RuntimeError("bug"))),
            accepted,
            OutboundMessage(text="Hello."),
        )
    events = [(entry["event"], entry.get("cause")) for entry in logs]
    assert ("speaking.prepare_failed", None) in events
    assert ("speaking.reply", "error") in events


async def test_a_label_sent_as_written_is_counted_in_the_reply_event(container: Container) -> None:
    speaker = WrittenSpeaker(
        lambda r, s: s.text if s.text == "View" else f"हिंदी {s.text}",
        retry="labels",
        echoed=frozenset({"View"}),
    )
    body, logs = await chat_menu(container, speaker)
    assert body["content"]["options"][1]["title"] == "View"  # type: ignore[index]
    (reply,) = [entry for entry in logs if entry["event"] == "speaking.reply"]
    assert (reply["labels_echoed"], reply["outcome"], reply["menu_fallback"]) == (
        1,
        "spoken",
        False,
    )
