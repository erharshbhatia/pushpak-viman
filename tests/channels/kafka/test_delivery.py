"""Kafka delivery, contact identity and the set-phone operation, on memory storage."""

import ast
import json
import shutil
from collections.abc import AsyncIterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from connectors_builtin.contact import Contacts
from connectors_builtin.models import SetPhone
from engine.bootstrap import Container, build_container, build_outbox_delivery
from engine.channels.kafka.contract import outbound_record, parse_inbound
from engine.channels.kafka.delivery import (
    CHOOSE_PROMPT,
    KafkaContactPhonePublisher,
    KafkaDelivery,
    customer_language,
    message_uuid,
    plan_parts,
    plan_spoken_parts,
    split_text,
)
from engine.channels.port import Delivered, DeliveryFailed
from engine.channels.rendering import PLATFORM_LIMITS, WEB_LIMITS
from engine.conversation.reading import Control, Reading, Request
from engine.conversation.turn_gateway import (
    ChannelSessionMismatch,
    GatewaySettings,
    InboundMessage,
    TurnGateway,
)
from engine.conversation.understanding import TurnUnderstanding
from engine.conversation.wake_context import ConversationValues
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, ConversationStatus, TurnDirection, TurnRecord
from engine.domain.ids import UuidV7Generator
from engine.domain.outcome import RenderedMessage, StoredAttachment
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.response.composer import outbound_message
from engine.response.composer_types import Choice, OutboundMessage
from engine.response.outbox import OutboxDelivery, ReplyWriter
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import OperationContext
from tests.conftest import make_settings
from tests.conversation.harness import GRAPHS, chat_harness

USER = "11111111-2222-4333-8444-555566667777"
SESSION = "99999999-8888-4777-8666-555544443333"
MSG = "0b2f3c4d-1111-4222-8333-444455556666"
CHANNELS = {"WHATSAPP": "whatsapp", "VOICE": "voice", "WEB": "webchat"}


class FakeProducer:
    def __init__(self, *, fail: bool = False, fail_after: int | None = None) -> None:
        self.sent: list[tuple[str, str, bytes, Mapping[str, bytes]]] = []
        self.fail = fail
        self.fail_after = fail_after

    async def send(
        self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
    ) -> None:
        if self.fail or self.fail_after == len(self.sent):
            raise ConnectionError("broker down")
        self.sent.append((topic, key, value, headers))

    async def stop(self) -> None: ...

    def bodies(self) -> list[dict[str, object]]:
        return [json.loads(value) for _, _, value, _ in self.sent]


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


def _gateway(container: Container) -> TurnGateway:
    return TurnGateway(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        settings=GatewaySettings(
            tenant_id=container.settings.runtime.tenant_id,
            lease_ttl=timedelta(seconds=30),
            coalesce_window=timedelta(seconds=1),
        ),
    )


def _inbound(
    channel: str = "WHATSAPP",
    mobile: str | None = "915550000001",
    *,
    session: str | None = SESSION,
    message: str = MSG,
    arrived: datetime | None = None,
    sender: str = "915550000001",
    call_id: str | None = "voice-room-1",
) -> InboundMessage:
    body = json.dumps(
        {
            "messageId": message,
            "userId": USER,
            "channel": channel,
            "address": "sess" if channel == "WEB" else sender,
            "content": {"type": "TEXT", "text": "hi"},
            "sessionId": session,
            "mobileNumber": mobile,
            "receivedAt": arrived.isoformat() if arrived is not None else None,
            "callId": call_id if channel == "VOICE" else None,
        }
    ).encode()
    headers = {"eventType": b"message.inbound", "eventId": b"e1", "correlationId": b"c1"}
    parsed = parse_inbound(body, headers, CHANNELS)
    assert isinstance(parsed, InboundMessage)
    return parsed


async def test_new_whatsapp_session_opens_a_new_conversation_without_reopening_older_ones(
    container: Container, frozen_clock: FrozenClock
) -> None:
    gateway = _gateway(container)
    now = frozen_clock.now()
    legacy = _inbound(session=None)
    first = await gateway.accept(legacy)
    attached = await gateway.accept(_inbound(message=str(UUID(int=1)), arrived=now))
    new_session = str(UUID(int=2))
    second = await gateway.accept(
        _inbound(session=new_session, message=str(UUID(int=3)), arrived=now + timedelta(minutes=1))
    )
    duplicate = await gateway.accept(legacy)
    late = await gateway.accept(_inbound(message=str(UUID(int=4)), arrived=now))
    unseen_older = await gateway.accept(
        _inbound(session=str(UUID(int=5)), message=str(UUID(int=6)), arrived=now)
    )
    same_session = await gateway.accept(_inbound(session=new_session, message=str(UUID(int=7))))

    assert attached.conversation.conversation_id == first.conversation.conversation_id
    assert attached.conversation.channel_session_id == UUID(SESSION)
    assert second.conversation.conversation_id != first.conversation.conversation_id
    assert duplicate.conversation.conversation_id == first.conversation.conversation_id
    assert not duplicate.created
    assert late.conversation.conversation_id == first.conversation.conversation_id
    assert late.conversation.status is ConversationStatus.CLOSED
    assert unseen_older.conversation.status is ConversationStatus.CLOSED
    assert same_session.conversation.conversation_id == second.conversation.conversation_id
    async with container.uow_factory() as uow:
        active = await uow.conversations.find_open_for_contact(first.conversation.contact_id)
        assert active is not None
        assert active.conversation_id == second.conversation.conversation_id


@pytest.mark.parametrize("same_session", [True, False], ids=["reopened-session", "new-session"])
@pytest.mark.parametrize("status", [CaseStatus.WAITING, CaseStatus.RESOLVED])
async def test_returning_session_preserves_history_and_original_issue_linkage(
    container: Container, frozen_clock: FrozenClock, same_session: bool, status: CaseStatus
) -> None:
    gateway = _gateway(container)
    first = await gateway.accept(_inbound())
    original = Case(
        case_id=CaseId(container.ids.new()),
        tenant_id=container.settings.runtime.tenant_id,
        status=status,
        owner=CaseOwner.AUTOMATION,
        priority=3,
        version=1,
        opened_at=frozen_clock.now(),
        customer_ref="account:A",
        intent="TOY_PAY",
        details={"period": "2026-12"},
    )
    async with container.uow_factory() as uow:
        await uow.cases.open(original)
        await uow.cases.link_conversation(
            original.case_id,
            first.conversation.conversation_id,
            tenant_id=original.tenant_id,
            now=frozen_clock.now(),
        )
        await uow.commit()

    # The platform may return the old session after idle closure or open a fresh one.
    # Neither outcome is permission to change the old issue's account, result or history.
    frozen_clock.advance(timedelta(minutes=31))
    returning = await gateway.accept(
        _inbound(
            session=SESSION if same_session else str(UUID(int=2)),
            message=str(UUID(int=3)),
            arrived=frozen_clock.now(),
        )
    )
    async with container.uow_factory() as uow:
        history = await uow.turns.recent(returning.conversation.conversation_id, limit=10)
        linked = await uow.cases.list_for_conversation(
            returning.conversation.conversation_id, opened_since=original.opened_at, limit=10
        )
        assert await uow.cases.get(original.case_id) == original
        assert await uow.cases.list_conversations(original.case_id, limit=10) == [
            first.conversation.conversation_id
        ]
        assert await uow.turns.get(first.turn.turn_id) == first.turn

    assert (
        returning.conversation.conversation_id == first.conversation.conversation_id
    ) is same_session
    assert (first.turn.turn_id in {turn.turn_id for turn in history}) is same_session
    assert [case.case_id for case in linked] == ([original.case_id] if same_session else [])


async def test_existing_whatsapp_session_rejects_a_different_sender(container: Container) -> None:
    gateway = _gateway(container)
    first = await gateway.accept(_inbound())
    alias = await gateway.accept(_inbound(mobile="5550000001", message=str(UUID(int=1))))
    assert alias.conversation.conversation_id == first.conversation.conversation_id

    with pytest.raises(ChannelSessionMismatch):
        await gateway.accept(_inbound(sender="915550000002", message=str(UUID(int=2))))
    with pytest.raises(ChannelSessionMismatch):
        await gateway.accept(_inbound(sender="915550000002"))


def _delivery(container: Container, producer: FakeProducer, name: str) -> KafkaDelivery:
    return KafkaDelivery(
        name=name,
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
    )


def _choices(n: int) -> tuple[Choice, ...]:
    return tuple(Choice(label=f"Option number {i} is long", payload=f"p{i}") for i in range(n))


def test_short_text_with_options_is_one_interactive_record() -> None:
    parts = plan_parts(OutboundMessage(text="Pick", choices=_choices(2)))
    assert len(parts) == 1
    assert parts[0].options[0] == ("p0", "Option number 0 is…", None)


def test_long_text_with_options_is_split_into_text_then_a_prompt_with_the_options() -> None:
    text = "word " * 400
    parts = plan_parts(OutboundMessage(text=text, choices=_choices(2)))
    assert [part.options == () for part in parts] == [True, False]
    assert parts[-1].text == CHOOSE_PROMPT
    assert "".join(parts[0].text.split()) == "".join(text.split())


def test_more_than_three_choices_become_a_list_of_ten_rows_at_most() -> None:
    (part,) = plan_parts(OutboundMessage(text="Pick", choices=_choices(25)))
    assert len(part.options) == 10
    assert all(len(title) <= PLATFORM_LIMITS.row_title_max for _, title, _ in part.options)


async def test_web_delivery_keeps_a_long_menu_in_one_record_and_retry(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound("WEB", mobile=None))
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="webchat",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        limits=WEB_LIMITS,
    )
    choices = tuple(Choice(label=f"Item {i}", payload=f"p{i}") for i in range(13))
    reply = OutboundMessage(
        text="Pick one",
        choices=choices,
        delivery_key=f"{accepted.turn.turn_id}:0",
    )

    for _ in range(2):
        assert isinstance(
            await delivery.deliver(accepted.conversation.conversation_id, reply), Delivered
        )

    first, retry = producer.sent
    assert first == retry
    body = json.loads(first[2])
    assert body["userId"] == USER
    assert body["content"]["options"] == [
        {"id": choice.payload, "title": choice.label} for choice in choices
    ]


def test_option_ids_stay_within_the_platform_limit() -> None:
    payload = "x" * 200
    (part,) = plan_parts(
        OutboundMessage(text="Pick", choices=(Choice(label="A", payload=payload),))
    )
    assert all(len(option_id) <= 200 for option_id, _, _ in part.options)


def test_text_without_options_over_the_text_limit_is_chunked() -> None:
    chunks = split_text("abc def " * 1000, PLATFORM_LIMITS.text_max)
    assert len(chunks) > 1
    assert all(len(chunk) <= PLATFORM_LIMITS.text_max for chunk in chunks)


async def test_a_reply_carries_the_inbound_ids_and_deterministic_message_ids(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound())
    producer = FakeProducer()
    delivery = _delivery(container, producer, "whatsapp")
    key = f"{accepted.turn.turn_id}:0"
    message = OutboundMessage(text="Pick", choices=_choices(2), delivery_key=key)
    assert isinstance(
        await delivery.deliver(accepted.conversation.conversation_id, message), Delivered
    )
    assert isinstance(
        await delivery.deliver(accepted.conversation.conversation_id, message), Delivered
    )
    (first, second) = producer.sent
    topic, record_key, _, headers = first
    assert (topic, record_key) == ("turn.outbound", USER)
    assert headers["eventType"] == b"message.outbound"
    assert headers["correlationId"] == b"c1"
    body = json.loads(first[2])
    assert body["inReplyTo"] == MSG
    assert body["messageId"] == str(message_uuid(key, 0))
    assert body["content"]["type"] == "INTERACTIVE"
    assert first[2] == second[2]
    assert first[3] == second[3]


@pytest.mark.parametrize(
    ("platform_channel", "engine_channel"), [("WEB", "webchat"), ("WHATSAPP", "whatsapp")]
)
@pytest.mark.parametrize(
    ("file_name", "mime_type"),
    [("Monthly invoice.pdf", None), ("Monthly payment QR.png", "image/png")],
)
async def test_a_split_reply_retries_with_one_attachment_and_stable_ids(
    container: Container,
    platform_channel: str,
    engine_channel: str,
    file_name: str,
    mime_type: str | None,
) -> None:
    accepted = await _gateway(container).accept(_inbound(platform_channel, mobile=None))
    producer = FakeProducer(fail_after=1)
    delivery = _delivery(container, producer, engine_channel)
    key = f"{accepted.turn.turn_id}:0"
    text = "An example caption. " * (PLATFORM_LIMITS.text_max // 20 + 1)
    message = OutboundMessage(
        text=text,
        choices=_choices(2),
        delivery_key=key,
        attachments=(
            StoredAttachment(media_id="media-1", file_name=file_name, mime_type=mime_type),
        ),
    )

    result = await delivery.deliver(accepted.conversation.conversation_id, message)
    assert isinstance(result, DeliveryFailed)
    assert result.retryable
    (first,) = producer.sent

    producer.fail_after = None
    assert isinstance(
        await delivery.deliver(accepted.conversation.conversation_id, message), Delivered
    )
    retry = producer.sent[1:]
    assert retry[0] == first
    records = [json.loads(record[2]) for record in retry]
    assert len(records) >= 3  # caption chunks followed by the choices prompt
    assert [record["messageId"] for record in records] == [
        str(message_uuid(key, index)) for index in range(len(records))
    ]
    expected_attachment = {"mediaId": "media-1", "fileName": file_name}
    if mime_type is not None:
        expected_attachment["mimeType"] = mime_type
    assert records[0]["content"]["attachments"] == [expected_attachment]
    assert all("attachments" not in record["content"] for record in records[1:])
    assert records[-1]["content"]["type"] == "INTERACTIVE"


async def test_a_runtime_enqueued_reply_answers_the_latest_inbound(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound())
    producer = FakeProducer()
    message = OutboundMessage(text="Payment received", delivery_key="traversal:3:0")
    await _delivery(container, producer, "whatsapp").deliver(
        accepted.conversation.conversation_id, message
    )
    body = producer.bodies()[0]
    assert producer.sent[0][3]["correlationId"] == b"c1"
    assert body["userId"] == USER
    assert body["inReplyTo"] == MSG


async def test_a_spoken_reply_delivers_the_current_reading_language_and_closes_the_call(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound("VOICE"))
    async with container.uow_factory() as uow:
        await uow.turns.mark_processed(
            accepted.turn.turn_id,
            now=container.clock.now(),
            understanding=TurnUnderstanding(
                source="model", reading=Reading(language="hi")
            ).stored(),
        )
        await uow.commit()
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=True,
    )

    result = await delivery.deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(
            text="**Goodbye.**", end_call=True, delivery_key=f"{accepted.turn.turn_id}:0"
        ),
    )

    assert isinstance(result, Delivered)
    (body,) = producer.bodies()
    assert body["customerLanguage"] == "hi"
    assert body["voice"] == {"endCall": True}
    assert body["content"] == {"type": "TEXT", "text": "Goodbye.", "options": []}


@pytest.mark.parametrize("call_id", ["voice-room-1", None])
@pytest.mark.parametrize(
    ("reading", "text", "expected_lines", "ends_call"),
    [
        (
            Reading(requests=[Request(intent="TOY_PAY", confidence=1.0)]),
            "I want to pay",
            ("welcome to Akasha Compute support", "How would you like to pay?"),
            False,
        ),
        (Reading(hazard=True), "there is a fire", ("Stay away", "Are you safe now?"), False),
        (
            Reading(control=Control.STOP),
            "goodbye",
            ("Write here any time you need something",),
            True,
        ),
    ],
)
async def test_voice_turns_keep_their_synchronous_replies_bound_to_the_call(
    tmp_path: Path,
    frozen_clock: FrozenClock,
    seeded_ids: UuidV7Generator,
    reading: Reading,
    text: str,
    expected_lines: tuple[str, ...],
    ends_call: bool,
    call_id: str | None,
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    for graph_id in ("toy_pay", "toy_alarm"):
        path = graphs / graph_id / "graph.yaml"
        path.write_text(path.read_text().replace("channels: [CLI]", "channels: [CLI, VOICE]"))

    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as chat:
        chat.reader.readings.append(reading)
        await chat.engine.handle_turn(replace(_inbound("VOICE", call_id=call_id), text=text))
        broker = FakeProducer()
        channel = KafkaDelivery(
            name="voice",
            uow_factory=chat.uow_factory,
            clock=frozen_clock,
            producer=broker,
            topic="turn.outbound",
            spoken=True,
        )
        delivery = OutboxDelivery(uow_factory=chat.uow_factory, clock=frozen_clock, channel=channel)
        await delivery.deliver_pending()

    replies = broker.bodies()
    assert len(replies) == len(expected_lines)
    for reply, expected in zip(replies, expected_lines, strict=True):
        assert reply["inReplyTo"] == MSG
        assert expected in str(reply["content"])
    if ends_call:
        assert replies[-1]["voice"] == {"endCall": True}
    else:
        assert all("voice" not in reply for reply in replies)


@pytest.mark.parametrize("channel", ["VOICE", "WHATSAPP"])
async def test_the_handoff_destination_survives_the_outbox_and_is_only_sent_for_voice(
    container: Container, frozen_clock: FrozenClock, channel: str
) -> None:
    gateway = _gateway(container)
    accepted = await gateway.accept(_inbound(channel))
    conversation_id = accepted.conversation.conversation_id
    name = CHANNELS[channel]
    message = RenderedMessage(
        response_id="connecting",
        text="Connecting you to a colleague.",
        voice_transfer_to="support_line",
        voice_transfer_turn_id=accepted.turn.turn_id,
        delivery_key="traversal:5:0",
    )
    writer = ReplyWriter(clock=container.clock, ids=container.ids, tenant_id="test")
    async with container.uow_factory() as uow:
        (turn_id,) = await writer.write(
            uow, conversation_id=conversation_id, channel=name, messages=[outbound_message(message)]
        )
        assert await writer.write(
            uow,
            conversation_id=conversation_id,
            channel=name,
            messages=[outbound_message(message)],
        ) == [turn_id]
        await uow.commit()

    producer = FakeProducer(fail=True)
    delivery = KafkaDelivery(
        name=name,
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=channel == "VOICE",
    )
    outbox = build_outbox_delivery(container, delivery)
    assert await outbox.deliver_pending() == 1
    assert not producer.sent

    frozen_clock.advance(timedelta(seconds=container.settings.conversation.delivery_retry_s))
    later = await gateway.accept(
        _inbound(channel, message=str(UUID(int=19)), arrived=frozen_clock.now())
    )
    assert later.conversation.conversation_id == conversation_id
    producer.fail = False
    assert await outbox.deliver_pending() == 1

    (body,) = producer.bodies()
    assert body["content"] == {
        "type": "TEXT",
        "text": "Connecting you to a colleague.",
        "options": [],
    }
    if channel == "VOICE":
        assert body["voice"] == {"transferTo": "support_line"}
        assert body["inReplyTo"] == MSG
    else:
        assert "voice" not in body


async def test_an_interrupted_goodbye_does_not_suppress_the_next_reply(
    container: Container,
) -> None:
    gateway = _gateway(container)
    first = await gateway.accept(_inbound("VOICE"))
    conversation_id = first.conversation.conversation_id
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        clock=container.clock,
        producer=producer,
        topic="turn.outbound",
        spoken=True,
    )
    await delivery.deliver(
        conversation_id,
        OutboundMessage(text="Goodbye.", end_call=True, delivery_key=f"{first.turn.turn_id}:0"),
    )

    next_message_id = str(UUID(int=25))
    next_turn = await gateway.accept(_inbound("VOICE", message=next_message_id))
    assert next_turn.conversation.conversation_id == conversation_id
    await delivery.deliver(
        conversation_id,
        OutboundMessage(text="Of course.", delivery_key=f"{next_turn.turn.turn_id}:0"),
    )

    goodbye, answer = producer.bodies()
    assert goodbye["voice"] == {"endCall": True}
    assert answer["inReplyTo"] == next_message_id
    assert answer["content"] == {"type": "TEXT", "text": "Of course.", "options": []}


async def test_voice_transfer_remains_the_last_reply_after_outbox_retry_and_redial(
    container: Container, frozen_clock: FrozenClock
) -> None:
    gateway = _gateway(container)
    accepted = await gateway.accept(_inbound("VOICE"))
    conversation_id = accepted.conversation.conversation_id
    writer = ReplyWriter(clock=container.clock, ids=container.ids, tenant_id="test")

    async def queue(*messages: OutboundMessage, turn_id: TurnId | None = None) -> None:
        async with container.uow_factory() as uow:
            await writer.write(
                uow,
                conversation_id=conversation_id,
                channel="voice",
                messages=messages,
                originating_turn_id=turn_id,
            )
            await uow.commit()

    def transfer(turn_id: TurnId, target: str) -> OutboundMessage:
        return OutboundMessage(
            text=f"Connecting you to {target}.",
            voice_transfer_to=target,
            voice_transfer_turn_id=turn_id,
        )

    def delivery(producer: FakeProducer) -> KafkaDelivery:
        return KafkaDelivery(
            name="voice",
            uow_factory=container.uow_factory,
            clock=container.clock,
            producer=producer,
            topic="turn.outbound",
            spoken=True,
        )

    class LostAcknowledgement(FakeProducer):
        async def send(
            self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
        ) -> None:
            await super().send(topic, key=key, value=value, headers=headers)
            raise ConnectionError("acknowledgement lost after append")

    await queue(transfer(accepted.turn.turn_id, "PLATFORM"))
    ambiguous = LostAcknowledgement()
    assert await build_outbox_delivery(container, delivery(ambiguous)).deliver_pending() == 1
    (first_attempt,) = ambiguous.bodies()

    frozen_clock.advance(timedelta(seconds=container.settings.conversation.delivery_retry_s))
    later = await gateway.accept(_inbound("VOICE", message=str(UUID(int=20))))
    await queue(
        transfer(later.turn.turn_id, "COMMERCIAL"),
        OutboundMessage(text="Late background reply."),
        OutboundMessage(text="Late goodbye.", end_call=True),
        turn_id=later.turn.turn_id,
    )
    new_call = await gateway.accept(
        _inbound("VOICE", message=str(UUID(int=21)), call_id="voice-room-2")
    )
    assert new_call.conversation.conversation_id == conversation_id
    await queue(OutboundMessage(text="Delayed reply without a call."))
    await queue(
        OutboundMessage(text="New call goodbye.", end_call=True), turn_id=new_call.turn.turn_id
    )

    broker = FakeProducer()
    assert await build_outbox_delivery(container, delivery(broker)).deliver_pending() == 6
    first, next_call = broker.bodies()
    assert first["voice"] == {"transferTo": "PLATFORM"}
    assert first["inReplyTo"] == MSG
    assert first["messageId"] == first_attempt["messageId"]
    assert broker.sent[0][3]["eventId"] == ambiguous.sent[0][3]["eventId"]
    assert next_call["voice"] == {"endCall": True}
    assert next_call["inReplyTo"] == str(UUID(int=21))


async def test_a_voice_handoff_without_its_initiating_turn_is_not_sent(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound("VOICE"))
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=True,
    )

    result = await delivery.deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(text="Connecting you.", voice_transfer_to="support_line"),
    )
    assert isinstance(result, DeliveryFailed)
    assert not result.retryable
    assert not producer.sent


@pytest.mark.parametrize(
    ("field", "value", "missing"),
    [
        ("callId", " ", "call id"),
        ("messageId", None, "inbound message id"),
        ("messageId", "not-a-uuid", "inbound message id"),
    ],
)
@pytest.mark.parametrize("transfer", [False, True])
async def test_an_async_voice_reply_requires_a_safe_origin(
    container: Container, field: str, value: str | None, missing: str, transfer: bool
) -> None:
    inbound = _inbound("VOICE")
    inbound = replace(inbound, metadata={**inbound.metadata, field: value})
    accepted = await _gateway(container).accept(inbound)
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=True,
    )
    result = await delivery.deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(
            text="The wait ended.",
            delivery_key="timer:0",
            voice_reply_turn_id=accepted.turn.turn_id,
            asynchronous_voice_reply=True,
            voice_transfer_to="COMMERCIAL" if transfer else None,
        ),
    )

    if transfer:
        assert result == DeliveryFailed(error=f"voice transfer has no {missing}", retryable=False)
    else:
        assert result == Delivered()
    assert not producer.sent


async def test_an_async_voice_handoff_with_a_named_turn_is_suppressed_after_redial(
    container: Container,
) -> None:
    gateway = _gateway(container)
    accepted = await gateway.accept(_inbound("VOICE"))
    await gateway.accept(_inbound("VOICE", message=str(UUID(int=31)), call_id="voice-room-2"))
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=True,
    )
    result = await delivery.deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(
            text="Connecting you now.",
            voice_transfer_to="COMMERCIAL",
            voice_transfer_turn_id=accepted.turn.turn_id,
            asynchronous_voice_reply=True,
        ),
    )

    assert result == Delivered()
    assert not producer.sent


@pytest.mark.parametrize(
    ("text", "missing_field", "error"),
    [
        ("**📞**", None, "voice transfer has no speakable announcement"),
        ("Connecting you.", "messageId", "voice transfer has no inbound message id"),
        ("Connecting you.", "callId", "voice transfer has no call id"),
    ],
)
async def test_an_unusable_voice_handoff_is_a_terminal_delivery_failure(
    container: Container, text: str, missing_field: str | None, error: str
) -> None:
    inbound = _inbound("VOICE")
    if missing_field is not None:
        metadata = dict(inbound.metadata)
        del metadata[missing_field]
        inbound = replace(inbound, metadata=metadata)
    accepted = await _gateway(container).accept(inbound)
    producer = FakeProducer()
    delivery = KafkaDelivery(
        name="voice",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
        clock=container.clock,
        spoken=True,
    )

    result = await delivery.deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(
            text=text,
            voice_transfer_to="support_line",
            voice_transfer_turn_id=accepted.turn.turn_id,
        ),
    )

    assert result == DeliveryFailed(error=error, retryable=False)
    assert not producer.sent


async def test_a_failing_broker_is_a_retryable_delivery_failure(container: Container) -> None:
    accepted = await _gateway(container).accept(_inbound())
    result = await _delivery(container, FakeProducer(fail=True), "whatsapp").deliver(
        accepted.conversation.conversation_id, OutboundMessage(text="x", delivery_key="k:0")
    )
    assert isinstance(result, DeliveryFailed)
    assert result.retryable


async def test_inbound_metadata_is_stored_in_the_turn_content(container: Container) -> None:
    accepted = await _gateway(container).accept(_inbound())
    meta = accepted.turn.content["meta"]
    assert isinstance(meta, dict)
    assert meta["userId"] == USER
    assert meta["sessionId"] == SESSION
    assert meta["messageId"] == MSG
    assert meta["eventId"] == "e1"
    assert meta["correlationId"] == "c1"
    assert meta["channel"] == "WHATSAPP"
    assert accepted.turn.content["text"] == "hi"
    assert accepted.turn.content["button"] is None


async def test_whatsapp_contact_is_the_mobile_and_web_is_the_user_id(
    container: Container,
) -> None:
    gateway = _gateway(container)
    whatsapp = await gateway.accept(_inbound("WHATSAPP"))
    web = await gateway.accept(_inbound("WEB", mobile=None))
    async with container.uow_factory() as uow:
        wa_state = await uow.conversation_states.load(whatsapp.conversation.conversation_id)
        web_state = await uow.conversation_states.load(web.conversation.conversation_id)
    assert wa_state is not None
    assert web_state is not None
    assert wa_state.state.contact.user_key == "915550000001"
    assert web_state.state.contact.user_key == USER
    assert web.conversation.channel == "webchat"


async def _mobile(container: Container, conversation_id: ConversationId) -> object:
    async with container.uow_factory() as uow:
        record = await uow.conversation_states.load(conversation_id)
        assert record is not None
        contact = record.state.contact
        return contact.phone or contact.user_key


async def test_web_contact_resolves_to_the_stored_phone_once_known(container: Container) -> None:
    gateway = _gateway(container)
    first = await gateway.accept(_inbound("WEB", mobile=None))
    conversation_id = first.conversation.conversation_id
    assert await _mobile(container, conversation_id) == USER
    again = await gateway.accept(
        replace(_inbound("WEB", mobile="915550000001"), channel_msg_id="second")
    )
    assert again.conversation.conversation_id == conversation_id
    assert await _mobile(container, conversation_id) == "915550000001"
    async with container.uow_factory() as uow:
        record = await uow.conversation_states.load(conversation_id)
    assert record is not None
    assert record.version == 1


async def test_wake_context_reads_the_stored_phone(container: Container) -> None:
    accepted = await _gateway(container).accept(_inbound("WEB", mobile="915550000001"))
    async with container.uow_factory() as uow:
        record = await uow.conversation_states.load(accepted.conversation.conversation_id)
    assert record is not None
    assert record.state.contact.phone == "915550000001"
    assert ConversationValues is not None


async def test_set_phone_records_it_and_publishes_the_session_event_for_web(
    container: Container, frozen_clock: FrozenClock
) -> None:
    accepted = await _gateway(container).accept(_inbound("WEB", mobile=None))
    producer = FakeProducer()
    publisher = KafkaContactPhonePublisher(
        web_channel="webchat",
        uow_factory=container.uow_factory,
        producer=producer,
        topic="turn.outbound",
    )
    contacts = Contacts(
        container.uow_factory,
        clock=frozen_clock,
        tenant_id=container.settings.runtime.tenant_id,
        phone_publisher=publisher,
    )
    conversation_id = accepted.conversation.conversation_id
    request = SetPhone(mobile="+91 55500 00001")
    context = OperationContext(turn_id=accepted.turn.turn_id)
    assert not isinstance(await contacts.set_phone(request, context), ToolError)
    assert not isinstance(await contacts.set_phone(request, context), ToolError)
    assert await _mobile(container, conversation_id) == "915550000001"
    assert len(producer.sent) == 2  # a repeat is sent again; the platform ignores it
    assert producer.sent[0][3]["eventType"] == b"session.mobile_number_updated"
    assert producer.sent[0][3]["eventId"] == producer.sent[1][3]["eventId"]
    assert producer.bodies()[0] == {
        "sessionId": SESSION,
        "userId": USER,
        "mobileNumber": "915550000001",
    }


async def test_set_phone_publishes_nothing_for_whatsapp_and_rejects_bad_input(
    container: Container, frozen_clock: FrozenClock
) -> None:
    accepted = await _gateway(container).accept(_inbound("WHATSAPP"))
    producer = FakeProducer()
    contacts = Contacts(
        container.uow_factory,
        clock=frozen_clock,
        tenant_id=container.settings.runtime.tenant_id,
        phone_publisher=KafkaContactPhonePublisher(
            web_channel="webchat",
            uow_factory=container.uow_factory,
            producer=producer,
            topic="turn.outbound",
        ),
    )
    context = OperationContext(turn_id=accepted.turn.turn_id)
    ok = await contacts.set_phone(SetPhone(mobile="915550000001"), context)
    bad = await contacts.set_phone(SetPhone(mobile="12"), context)
    assert not isinstance(ok, ToolError)
    assert isinstance(bad, ToolError)
    assert bad.category is ToolErrorCategory.INVALID_INPUT
    assert producer.sent == []


async def test_set_phone_fails_retryably_when_the_broker_is_down(
    container: Container, frozen_clock: FrozenClock
) -> None:
    accepted = await _gateway(container).accept(_inbound("WEB", mobile=None))
    contacts = Contacts(
        container.uow_factory,
        clock=frozen_clock,
        tenant_id=container.settings.runtime.tenant_id,
        phone_publisher=KafkaContactPhonePublisher(
            web_channel="webchat",
            uow_factory=container.uow_factory,
            producer=FakeProducer(fail=True),
            topic="turn.outbound",
        ),
    )
    result = await contacts.set_phone(
        SetPhone(mobile="915550000001"), OperationContext(turn_id=accepted.turn.turn_id)
    )
    assert isinstance(result, ToolError)
    assert result.category.retryable


def test_no_code_path_emits_session_resolved() -> None:
    """The platform closes sessions: no module has the event type as a string or a type for it."""
    root = Path(__file__).resolve().parents[3] / "engine" / "src" / "engine"
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            literal = isinstance(node, ast.Constant) and node.value == "session.resolved"
            name = str(getattr(node, "id", None) or getattr(node, "name", ""))
            named = isinstance(node, ast.Name | ast.ClassDef | ast.alias) and (
                "SessionResolved" in name
            )
            if literal or named:
                offenders.append(path.name)
    assert offenders == []


def test_message_ids_are_stable_and_distinct_per_part() -> None:
    assert message_uuid("k:0", 0) == message_uuid("k:0", 0)
    assert message_uuid("k:0", 0) != message_uuid("k:0", 1)
    assert isinstance(message_uuid("k", 0), UUID)


def test_list_rows_carry_their_description_cut_to_the_row_limit() -> None:
    choices = tuple(
        Choice(label=f"Row {i}", payload=f"p{i}", description="A full question. " * 8)
        for i in range(4)
    )
    (part,) = plan_parts(OutboundMessage(text="Pick", choices=choices))
    descriptions = [description for _, _, description in part.options]
    assert all(
        d is not None and len(d) <= PLATFORM_LIMITS.row_description_max for d in descriptions
    )
    first = descriptions[0]
    assert first is not None
    assert first.endswith("…")


def test_reply_buttons_carry_no_description() -> None:
    choices = tuple(
        Choice(label=f"B{i}", payload=f"p{i}", description="Under it") for i in range(2)
    )
    (part,) = plan_parts(OutboundMessage(text="Pick", choices=choices))
    assert [description for _, _, description in part.options] == [None, None]


def test_a_phone_call_hears_its_options_with_the_key_for_each() -> None:
    message = OutboundMessage(
        text="*Which invoice* do you need? 🙂",
        choices=(
            Choice(label="Current month invoice", payload="p0"),
            Choice(label="Previous invoices", payload="p1"),
        ),
    )

    (part,) = plan_spoken_parts(message)

    assert part.text == (
        "Which invoice do you need? Say or press 1 for Current month invoice, 2 for Previous invoices."
    )
    assert part.options == (
        ("p0", "Current month invoice", None),
        ("p1", "Previous invoices", None),
    )


def test_a_phone_call_keys_nine_options_and_names_the_rest() -> None:
    (part,) = plan_spoken_parts(OutboundMessage(text="", choices=_choices(11)))

    assert len(part.options) == 9
    assert part.text.startswith("Please choose. Say or press 1 for Option number 0 is long,")
    assert part.text.endswith("Or say Option number 9 is long, Option number 10 is long.")


def test_a_phone_call_reply_without_options_is_plain_speech() -> None:
    (part,) = plan_spoken_parts(OutboundMessage(text="- Your invoice is **paid**.\n- Thank you"))

    assert part == plan_spoken_parts(OutboundMessage(text="Your invoice is paid. Thank you"))[0]
    assert part.options == ()


def test_a_voice_transfer_never_becomes_a_menu_or_requests_digits() -> None:
    message = OutboundMessage(text="Connecting you now.", voice_transfer_to="PLATFORM").model_copy(
        update={"choices": _choices(2), "digits": 4, "end_call": True}
    )
    (part,) = plan_spoken_parts(message)

    assert part.text == "Connecting you now."
    assert part.transfer_to == "PLATFORM"
    assert part.options == ()
    assert part.collect_digits is None
    assert not part.end_call


def test_a_phone_call_may_key_in_a_number_answer() -> None:
    (part,) = plan_spoken_parts(OutboundMessage(text="What is your customer ID?", digits=11))

    assert part.text == "What is your customer ID? You can say it, or enter it on your keypad."
    assert part.collect_digits == 11


def test_the_voice_instruction_goes_on_the_record_only_when_there_is_one() -> None:
    def body(collect_digits: int | None) -> dict[str, object]:
        record = outbound_record(
            message_id=UUID(int=1),
            user_id=str(UUID(int=2)),
            in_reply_to=None,
            correlation_id=None,
            text="ID?",
            options=[],
            created_at=datetime(2026, 12, 10, tzinfo=UTC),
            event_id=UUID(int=3),
            collect_digits=collect_digits,
        )
        return dict(json.loads(record.body))

    assert body(11)["voice"] == {"collectDigits": {"maxDigits": 11}}
    assert "voice" not in body(None)


def _read_as(language: JsonValue, *, legacy: bool = False) -> TurnRecord:
    return TurnRecord(
        turn_id=TurnId(UUID(int=1)),
        tenant_id="t",
        conversation_id=ConversationId(UUID(int=2)),
        channel="platform",
        direction=TurnDirection.IN,
        content={},
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
        understanding=(
            {"layer": "AGENT", "proposed": {"language": language}}
            if legacy
            else {"version": 2, "source": "model", "reading": {"language": language}}
        ),
    )


@pytest.mark.parametrize(
    ("read", "sent"),
    [
        ("hi", "hi"),
        ("HI-in", "hi"),
        ("bn-Latn-IN", "bn"),
        (" bn ", "bn"),
        ("Hindi in Latin script", None),
        (None, None),
    ],
)
@pytest.mark.parametrize("legacy", [False, True], ids=["reading", "binding"])
def test_the_language_the_model_read_is_sent_as_a_bare_code(
    read: JsonValue, sent: str | None, legacy: bool
) -> None:
    assert customer_language(_read_as(read, legacy=legacy)) == sent


def test_a_turn_no_model_read_has_no_customer_language() -> None:
    shortcut = replace(_read_as("hi"), understanding={"layer": "SHORTCUT", "proposed": None})

    assert customer_language(shortcut) is None
    assert customer_language(replace(shortcut, understanding=None)) is None


def test_whatsapp_uses_the_original_language_before_channel_translation() -> None:
    original = replace(
        _read_as("en"),
        content={"meta": {"userId": USER, "channel": "WHATSAPP", "language": "bn-IN"}},
    )
    assert customer_language(original) == "bn"
    web = replace(original, content={"meta": {"userId": USER, "channel": "WEB", "language": "bn"}})
    assert customer_language(web) == "en"


def test_an_unsupported_language_request_never_accepts_the_commands_language() -> None:
    unsupported = replace(
        _read_as("en"),
        content={"meta": {"userId": USER, "channel": "WHATSAPP", "language": "en"}},
        understanding={
            "version": 2,
            "source": "model",
            "reading": {"language": "en"},
            "plan": {"action": {"kind": "LanguageChange", "language": None}},
        },
    )
    assert customer_language(unsupported) is None


async def test_background_replies_do_not_reapply_an_older_customer_language(
    container: Container,
) -> None:
    accepted = await _gateway(container).accept(_inbound())
    async with container.uow_factory() as uow:
        await uow.turns.mark_processed(
            accepted.turn.turn_id,
            now=container.clock.now(),
            understanding=TurnUnderstanding(
                source="model", reading=Reading(language="hi")
            ).stored(),
        )
        await uow.commit()
    producer = FakeProducer()
    await _delivery(container, producer, "whatsapp").deliver(
        accepted.conversation.conversation_id,
        OutboundMessage(text="A background update", delivery_key="traversal:0:0"),
    )
    (body,) = producer.bodies()
    assert "customerLanguage" not in body
    assert body["conversationId"] == str(accepted.conversation.conversation_id)


async def test_an_explicit_reply_language_survives_outbox_delivery(container: Container) -> None:
    accepted = await _gateway(container).accept(_inbound())
    producer = FakeProducer()
    message = OutboundMessage(
        text="From now on I'll reply in Bengali.",
        reply_language="bn",
        delivery_key=f"{accepted.turn.turn_id}:0",
    )
    await _delivery(container, producer, "whatsapp").deliver(
        accepted.conversation.conversation_id, message
    )
    (body,) = producer.bodies()
    assert body["replyLanguage"] == "bn"
    assert body["conversationId"] == str(accepted.conversation.conversation_id)


@pytest.mark.parametrize("source", ["form", "screen", "none"])
def test_a_current_turn_without_a_model_ignores_stray_language(source: str) -> None:
    turn = replace(
        _read_as("hi"),
        understanding={
            "version": 2,
            "source": source,
            "reading": {"language": "hi"},
            "proposed": {"language": "bn"},
        },
    )

    assert customer_language(turn) is None


def test_a_current_reading_does_not_fall_back_to_a_stray_legacy_language() -> None:
    turn = replace(
        _read_as(None),
        understanding={
            "version": 2,
            "source": "model",
            "reading": {"language": None},
            "proposed": {"language": "bn"},
        },
    )

    assert customer_language(turn) is None


def test_the_customer_language_goes_on_the_record_only_when_it_is_known() -> None:
    def body(language: str | None) -> dict[str, object]:
        record = outbound_record(
            message_id=UUID(int=1),
            user_id=str(UUID(int=2)),
            in_reply_to=None,
            correlation_id=None,
            text="Your invoice is ready.",
            options=[],
            created_at=datetime(2026, 12, 10, tzinfo=UTC),
            event_id=UUID(int=3),
            customer_language=language,
        )
        return dict(json.loads(record.body))

    assert body("hi")["customerLanguage"] == "hi"
    assert "customerLanguage" not in body(None)


def test_a_phone_call_is_told_to_say_a_word_a_chat_is_told_to_type() -> None:
    (part,) = plan_spoken_parts(
        OutboundMessage(
            text="Sorry, I couldn't finish that. Type 'menu' to see what I can help with."
        )
    )
    (other,) = plan_spoken_parts(OutboundMessage(text="Please send it again, or type 'menu'."))

    assert part.text == "Sorry, I couldn't finish that. Say 'menu' to see what I can help with."
    assert other.text == "Please send it again, or say 'menu'."
    assert (
        plan_spoken_parts(OutboundMessage(text="Which type of invoice?"))[0].text
        == "Which type of invoice?"
    )


def test_the_joiner_of_bengali_and_devanagari_spelling_is_kept_and_the_emoji_one_is_not() -> None:
    from engine.channels.kafka.delivery import spoken

    assert (
        spoken("\u09b0\u200d\u09cd\u09af\u09be\u09b2\u09bf")
        == "\u09b0\u200d\u09cd\u09af\u09be\u09b2\u09bf"
    )
    assert spoken("\u0930\u094d\u200d\u092f") == "\u0930\u094d\u200d\u092f"
    assert spoken("Done \U0001f468\u200d\U0001f469\u200d\U0001f467 thanks") == "Done thanks"
