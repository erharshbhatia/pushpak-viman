"""One engine-owned welcome, grounded in the current verified identity."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from pydantic import BaseModel

from engine.bootstrap import (
    build_container,
    build_conversation_engine,
    build_human_tasks,
    build_outbox_delivery,
)
from engine.channels.cli_delivery import CliDelivery
from engine.channels.kafka.contract import parse_inbound
from engine.channels.port import ChannelRendering
from engine.conversation.lines import ConfiguredLines
from engine.conversation.messages import ConversationMessages, load_messages
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading, Request
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import FrozenClock
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from engine.graph.tools import OpClass
from engine.observability.tracing import SpanKind, Tracer
from engine.persistence.memory.store import MemoryStore
from engine.persistence.ports.uow import UnitOfWork
from engine.response.composer_types import OutboundMessage
from engine.runtime.port import MessagesEvent, OutcomeEvent, OutcomeListener
from engine.settings import CustomerContextSettings
from engine.tools.sdk import (
    Connector,
    Freshness,
    InboundSessionBinding,
    InboundSessionBindingResult,
    OperationContext,
    OperationOutcome,
    RawResponse,
    operation,
)
from tests.conversation.harness import (
    GRAPHS,
    REPO,
    ChatHarness,
    ConstructedConsent,
    ConstructedPlacer,
    ConstructedReader,
    ConstructedValueReader,
    Printed,
    TestContextConnector,
    conversation_test_settings,
    texts,
)
from tests.graph_fixtures import load_registry
from tests.runtime.crash import SimulatedCrash
from tests.runtime.test_tracing_spans import RecordingTracer


def configured_messages() -> ConversationMessages:
    return load_messages(REPO / "config" / "conversation")


ACK = "Of course, let me help you with that."
"""The configured start acknowledgement (no model words it in these tests)."""


class IdentityRequest(BaseModel):
    conversation_id: UUID


class IdentityReply(BaseModel):
    authenticated: bool
    expires_at: datetime | None
    customer_name: str | None
    account_kind: str | None = None


class GreetingConnector(Connector):
    package = "greeting_test"

    def __init__(self, reply: IdentityReply) -> None:
        self.reply = reply
        self.calls: list[UUID] = []
        self.contact_channels: list[ContactChannel | None] = []

    def greeting_identity_operation(self) -> str:
        return "greeting_test.identity"

    @operation(
        "greeting_test.identity",
        op_class=OpClass.READ,
        request=IdentityRequest,
        response=IdentityReply,
        freshness=Freshness.REALTIME,
        graph_visible=False,
    )
    async def identity(
        self, request: IdentityRequest, context: OperationContext
    ) -> OperationOutcome:
        self.calls.append(request.conversation_id)
        self.contact_channels.append(
            context.contact.routing_channel() if context.contact is not None else None
        )
        return RawResponse(data=self.reply)


class OtherGreetingConnector(GreetingConnector):
    package = "other_greeting_test"

    def greeting_identity_operation(self) -> str:
        return "other_greeting_test.identity"

    @operation(
        "other_greeting_test.identity",
        op_class=OpClass.READ,
        request=IdentityRequest,
        response=IdentityReply,
        freshness=Freshness.REALTIME,
        graph_visible=False,
    )
    async def identity(
        self, request: IdentityRequest, context: OperationContext
    ) -> OperationOutcome:
        return await super().identity(request, context)


class SessionBindingConnector(Connector):
    package = "session_binding_test"

    def __init__(self, binding: InboundSessionBinding) -> None:
        self.binding = binding

    def inbound_session_binding(self) -> InboundSessionBinding:
        return self.binding


SESSION_ID = UUID(int=5)


def kafka_message(
    channel: str = "WHATSAPP", *, message_id: int = 1, session_id: UUID = SESSION_ID
) -> InboundMessage:
    inbound = parse_inbound(
        json.dumps(
            {
                "messageId": str(UUID(int=message_id)),
                "userId": str(UUID(int=2)),
                "channel": channel,
                "address": "445550000001",
                "content": {"type": "TEXT", "text": "help with my account"},
                "sessionId": str(session_id),
                "mobileNumber": "445550000001",
            }
        ).encode(),
        {},
        {"WHATSAPP": "whatsapp", "WEB": "webchat"},
    )
    assert isinstance(inbound, InboundMessage)
    return inbound


@asynccontextmanager
async def greeting_chat(
    clock: FrozenClock,
    ids: IdGenerator,
    identity: IdentityReply,
    *,
    outcome_observer: OutcomeListener | None = None,
    extra_connectors: Sequence[Connector] = (),
    tracer: Tracer | None = None,
) -> AsyncIterator[tuple[ChatHarness, GreetingConnector]]:
    settings = conversation_test_settings()
    settings = settings.model_copy(
        update={
            "conversation": settings.conversation.model_copy(
                update={
                    "customer_context": CustomerContextSettings(operation="context_test.lookup"),
                }
            )
        }
    )
    container = build_container(
        settings,
        clock=clock,
        ids=ids,
        persistence="memory",
        memory_store=MemoryStore(),
        configure_logs=False,
    )
    if tracer is not None:
        container = replace(container, tracer=tracer)
    connector = GreetingConnector(identity)
    context = TestContextConnector()
    reader = ConstructedReader()
    consent = ConstructedConsent()
    placer = ConstructedPlacer()
    values = ConstructedValueReader()
    engine = build_conversation_engine(
        container,
        load_registry(GRAPHS),
        connectors=[context, connector, *extra_connectors],
        owner="greeting-test-worker",
        reader=reader,
        consent_check=consent,
        placer=placer,
        value_reader=values,
        outcome_observer=outcome_observer,
        line_phraser=ConfiguredLines(),
    )
    chat = ChatHarness(
        engine=engine,
        reader=reader,
        consent=consent,
        clock=clock,
        placer=placer,
        values=values,
        uow_factory=container.uow_factory,
        customer_context=context,
        tasks=build_human_tasks(container),
    )

    async def sink(cid: UUID, message: OutboundMessage, _: ChannelRendering) -> None:
        chat.delivery_log.append(Printed(cid, message))

    chat.delivery = build_outbox_delivery(container, CliDelivery(sink))
    try:
        yield chat, connector
    finally:
        await engine.aclose()
        await container.aclose()


def verified(clock: FrozenClock, name: str | None = "Riley Chen") -> IdentityReply:
    return IdentityReply(
        authenticated=True,
        expires_at=clock.now() + timedelta(minutes=5),
        customer_name=name,
    )


def wants(intent: str) -> Reading:
    return Reading(requests=[Request(intent=intent, confidence=0.99)])


def welcome_count(messages: Sequence[OutboundMessage]) -> int:
    return sum(message.text.count("welcome to") for message in messages)


async def test_inbound_session_is_bound_before_prefetch_and_first_welcome(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    bound: list[tuple[ConversationId, UUID]] = []

    async def bind(
        conversation_id: ConversationId, session_id: UUID
    ) -> InboundSessionBindingResult:
        assert not chat.customer_context.calls
        assert not identity.calls
        bound.append((conversation_id, session_id))
        identity.reply = verified(frozen_clock)
        return InboundSessionBindingResult.BOUND

    guest = IdentityReply(authenticated=False, expires_at=None, customer_name=None)
    async with greeting_chat(
        frozen_clock, seeded_ids, guest, extra_connectors=(SessionBindingConnector(bind),)
    ) as (chat, identity):
        inbound = kafka_message()
        accepted = await chat.accept_only(inbound)
        chat.reader.readings.append(wants("TOY_PAY"))
        reply = await chat.engine.handle_turn(inbound)

        assert reply.conversation_id == accepted.conversation.conversation_id
        assert bound == [(accepted.conversation.conversation_id, SESSION_ID)]
        assert [call.conversation_id for call in chat.customer_context.calls] == [
            reply.conversation_id
        ]
        assert identity.calls == [reply.conversation_id]
        assert identity.contact_channels == [ContactChannel.WHATSAPP]
        assert texts(reply.messages).startswith(
            "Hello Riley Chen, welcome to Akasha Compute support!"
        )


async def test_webchat_cannot_bind_a_phone_or_a_messaging_session(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async def bind(_: ConversationId, __: UUID) -> InboundSessionBindingResult:
        pytest.fail("Webchat must never call the verified session binding")

    guest = IdentityReply(authenticated=False, expires_at=None, customer_name=None)
    async with greeting_chat(
        frozen_clock, seeded_ids, guest, extra_connectors=(SessionBindingConnector(bind),)
    ) as (chat, _):
        chat.reader.readings.append(wants("TOY_PAY"))
        reply = await chat.engine.handle_turn(kafka_message("WEB"))

        assert texts(reply.messages).startswith("Hello, welcome to Akasha Compute support!")


@pytest.mark.parametrize("confirmed_name", ["Riley Chen", None])
async def test_new_whatsapp_welcome_uses_only_the_confirmed_name(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, confirmed_name: str | None
) -> None:
    verified_login: IdentityReply | None = None
    guest = IdentityReply(authenticated=False, expires_at=None, customer_name=None)

    async def bind(_: ConversationId, __: UUID) -> InboundSessionBindingResult:
        identity.reply = verified_login or guest
        return InboundSessionBindingResult.BOUND

    async with greeting_chat(
        frozen_clock, seeded_ids, guest, extra_connectors=(SessionBindingConnector(bind),)
    ) as (chat, identity):
        chat.reader.readings.extend(wants("TOY_EXPLAIN") for _ in range(4))
        first = await chat.engine.handle_turn(kafka_message())
        verified_login = verified(frozen_clock, confirmed_name)
        same = await chat.engine.handle_turn(kafka_message(message_id=2))
        new = await chat.engine.handle_turn(kafka_message(message_id=3, session_id=UUID(int=8)))
        frozen_clock.advance(timedelta(minutes=6))
        expired = await chat.engine.handle_turn(kafka_message(message_id=4, session_id=UUID(int=9)))

        assert same.conversation_id == first.conversation_id
        assert new.conversation_id != first.conversation_id
        assert expired.conversation_id != new.conversation_id
        assert texts(first.messages).startswith("Hello, welcome to Akasha Compute support!")
        assert welcome_count(same.messages) == 0
        assert texts(new.messages).startswith(
            f"Hello {confirmed_name}, welcome to" if confirmed_name else "Hello, welcome to"
        )
        assert texts(expired.messages).startswith("Hello, welcome to Akasha Compute support!")


@pytest.mark.parametrize("result", [None, InboundSessionBindingResult.UNAVAILABLE])
async def test_unavailable_inbound_session_keeps_normal_guest_handling(
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
    monkeypatch: pytest.MonkeyPatch,
    result: InboundSessionBindingResult | None,
) -> None:
    monkeypatch.setattr("engine.conversation.manager.INBOUND_SESSION_TIMEOUT_S", 0.01)

    async def bind(_: ConversationId, __: UUID) -> InboundSessionBindingResult:
        if result is None:
            await asyncio.Event().wait()
            raise AssertionError("binding must time out")
        return result

    guest = IdentityReply(authenticated=False, expires_at=None, customer_name=None)
    async with greeting_chat(
        frozen_clock, seeded_ids, guest, extra_connectors=(SessionBindingConnector(bind),)
    ) as (chat, _):
        chat.reader.readings.append(wants("TOY_PAY"))
        reply = await chat.engine.handle_turn(kafka_message())

        assert texts(reply.messages).startswith("Hello, welcome to Akasha Compute support!")
        assert chat.customer_context.calls
        assert chat.reader.requests


async def test_conflicting_inbound_session_blocks_private_reads(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async def bind(_: ConversationId, __: UUID) -> InboundSessionBindingResult:
        return InboundSessionBindingResult.CONFLICT

    async with greeting_chat(
        frozen_clock,
        seeded_ids,
        verified(frozen_clock),
        extra_connectors=(SessionBindingConnector(bind),),
    ) as (chat, identity):
        reply = await chat.engine.handle_turn(kafka_message())

        assert reply.messages
        assert "Riley Chen" not in texts(reply.messages)
        assert not chat.reader.requests
        assert not chat.customer_context.calls
        assert not identity.calls


async def test_first_welcome_uses_the_current_verified_name(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock, " Riley Chen ")) as (
        chat,
        connector,
    ):
        opened = await chat.start()

        assert texts(opened.messages) == "Hello Riley Chen, welcome to Akasha Compute support!"
        assert welcome_count(opened.messages) == 1
        assert connector.calls == [opened.conversation_id]
        assert welcome_count(await chat.delivered()) == 1


async def test_multiple_identity_sources_use_generic_welcome_without_lookup(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    identity = verified(frozen_clock)
    other_source = OtherGreetingConnector(identity)
    async with greeting_chat(
        frozen_clock, seeded_ids, identity, extra_connectors=(other_source,)
    ) as (chat, primary_source):
        opened = await chat.start()

        assert texts(opened.messages).startswith("Hello, welcome to")
        assert primary_source.calls == other_source.calls == []


async def test_a_business_account_gets_the_business_welcome_instead_of_the_name(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    identity = verified(frozen_clock).model_copy(update={"account_kind": "BUSINESS"})
    async with greeting_chat(frozen_clock, seeded_ids, identity) as (chat, _):
        opened = await chat.start()

        assert texts(opened.messages) == configured_messages().greeting_business
        assert "Riley Chen" not in texts(opened.messages)


async def test_any_other_account_kind_is_welcomed_by_name(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    identity = verified(frozen_clock).model_copy(update={"account_kind": "PERSONAL"})
    async with greeting_chat(frozen_clock, seeded_ids, identity) as (chat, _):
        opened = await chat.start()

        assert texts(opened.messages).startswith("Hello Riley Chen,")


@pytest.mark.parametrize(
    "identity_case", ["anonymous", "expired", "no_expiry", "no_name", "blank_name"]
)
async def test_unverified_expired_or_missing_identity_uses_a_generic_welcome(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, identity_case: str
) -> None:
    identity = verified(frozen_clock)
    if identity_case == "anonymous":
        identity = identity.model_copy(update={"authenticated": False})
    elif identity_case == "expired":
        identity = identity.model_copy(
            update={"expires_at": frozen_clock.now() - timedelta(seconds=1)}
        )
    elif identity_case == "no_expiry":
        identity = identity.model_copy(update={"expires_at": None})
    elif identity_case == "no_name":
        identity = identity.model_copy(update={"customer_name": None})
    else:
        identity = identity.model_copy(update={"customer_name": " \t "})
    async with greeting_chat(frozen_clock, seeded_ids, identity) as (chat, _):
        opened = await chat.start()

        assert texts(opened.messages).startswith("Hello, welcome to")
        assert "Riley Chen" not in texts(opened.messages)
        assert welcome_count(await chat.delivered()) == 1


async def test_reopening_a_pending_question_does_not_add_another_welcome(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock)) as (chat, _):
        opened = await chat.start()
        started = await chat.say(button=intent_payload("TOY_PAY"))
        reopened = await chat.start()

        assert reopened.conversation_id == opened.conversation_id
        assert texts(reopened.messages) == "How would you like to pay?"
        assert texts(started.messages) == f"{ACK}\nHow would you like to pay?"
        assert welcome_count(await chat.delivered()) == 1


async def test_later_verification_does_not_send_a_second_welcome(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    anonymous = verified(frozen_clock).model_copy(update={"authenticated": False})
    async with greeting_chat(frozen_clock, seeded_ids, anonymous) as (chat, connector):
        opened = await chat.start()
        connector.reply = verified(frozen_clock)
        started = await chat.say(button=intent_payload("TOY_PAY"))

        assert texts(opened.messages).startswith("Hello, welcome to")
        assert texts(started.messages) == f"{ACK}\nHow would you like to pay?"
        assert welcome_count(await chat.delivered()) == 1


@pytest.mark.parametrize(
    ("intent", "graph", "business_text"),
    [
        ("TOY_PAY", "toy_pay", "How would you like to pay?"),
        ("TOY_EXPLAIN", "toy_explain", "Here is the explanation."),
    ],
)
async def test_first_inbound_request_keeps_its_intent_and_welcomes_once_in_delivery_order(
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
    intent: str,
    graph: str,
    business_text: str,
) -> None:
    """The INFORM graph commits its first reply before the enclosing turn is saved; the start
    acknowledgement is written before the run speaks, so the welcome rides on it."""
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock)) as (chat, _):
        reply = await chat.say("Please help with this request", reading=wants(intent))
        delivered = await chat.delivered()

        assert reply.understanding is not None
        assert reply.understanding.target_graph == graph
        assert business_text in texts(delivered)
        assert reply.messages[0].text == delivered[0].text
        assert welcome_count(reply.messages) == 1
        assert delivered[0].text == f"Hello Riley Chen, welcome to Akasha Compute support!\n\n{ACK}"
        assert business_text in texts(delivered[1:])
        assert welcome_count(delivered) == 1
        if intent == "TOY_EXPLAIN":
            assert "Is that clear?" in texts(delivered)


async def test_repeated_hi_does_not_repeat_the_welcome_or_block_a_later_request(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock)) as (chat, _):
        await chat.say("Hi", reading=Reading())
        second = await chat.say("Hi", reading=Reading())
        business = await chat.say("I need to pay", reading=wants("TOY_PAY"))

        assert welcome_count(second.messages) == 0
        assert business.understanding is not None
        assert business.understanding.target_graph == "toy_pay"
        assert "How would you like to pay?" in texts(business.messages)
        assert welcome_count(await chat.delivered()) == 1


async def test_duplicate_first_message_replays_without_delivering_another_welcome(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock)) as (chat, _):
        first = await chat.say("I need to pay", msg_id="first-request", reading=wants("TOY_PAY"))
        first_delivery = await chat.delivered()
        duplicate = await chat.say("I need to pay", msg_id="first-request")

        assert duplicate.duplicate
        # The same replies (the first reply's sync copy also carries its outbox keys).
        assert [m.model_copy(update={"delivery_key": None}) for m in duplicate.messages] == [
            m.model_copy(update={"delivery_key": None}) for m in first.messages
        ]
        assert welcome_count(first_delivery) == 1
        assert await chat.delivered() == []
        assert len(chat.reader.requests) == 1


@pytest.mark.parametrize("explicit_open", [True, False], ids=["opening", "inform_checkpoint"])
async def test_delivered_name_is_excluded_from_later_reader_history_without_losing_business_text(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, explicit_open: bool
) -> None:
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock)) as (chat, _):
        if explicit_open:
            await chat.start()
        await chat.say("Please explain", reading=wants("TOY_EXPLAIN"))
        delivered = await chat.delivered()
        assert "Hello Riley Chen," in texts(delivered)
        assert all("welcome_length" not in message.model_dump() for message in delivered)

        await chat.say("Please repeat that", reading=Reading(control=Control.REPEAT))
        history = chat.reader.requests[-1].input.recent
        assistant_text = "\n".join(turn.text for turn in history if turn.speaker == "assistant")

        assert "Here is the explanation." in assistant_text
        assert "Is that clear?" in assistant_text
        assert "Riley Chen" not in assistant_text
        assert "welcome to" not in assistant_text
        assert "Hello" not in assistant_text


class CrashBeforeFirstMessage:
    def __init__(self) -> None:
        self.crashed = False

    async def on_messages(self, _: UnitOfWork, __: MessagesEvent) -> None:
        if not self.crashed:
            self.crashed = True
            raise SimulatedCrash("before the first outbound message commits")

    async def on_outcome(self, _: UnitOfWork, __: OutcomeEvent) -> None:
        return None


async def test_worker_recovery_uses_one_generic_welcome_without_reusing_named_evidence(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    observer = CrashBeforeFirstMessage()
    async with greeting_chat(
        frozen_clock,
        seeded_ids,
        verified(frozen_clock),
        outcome_observer=observer,
    ) as (chat, connector):
        with pytest.raises(SimulatedCrash):
            await chat.say("Please explain", reading=wants("TOY_EXPLAIN"))
        # The acknowledgement was committed before the run started, with the
        # welcome this worker had; the run's first message is what the crash lost.
        before = await chat.delivered()
        assert [m.text for m in before] == [
            f"Hello Riley Chen, welcome to Akasha Compute support!\n\n{ACK}"
        ]

        await chat.advance(timedelta(seconds=31))
        recovered = await chat.delivered()

        assert "Here is the explanation." in texts(recovered)
        assert "Riley Chen" not in texts(recovered)
        assert welcome_count(recovered) == 0  # one welcome in the whole chat
        assert len(connector.calls) == 1

        await chat.advance(timedelta(seconds=31))
        assert await chat.delivered() == []


async def test_the_identity_read_is_a_tool_span_under_the_conversation_start(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock), tracer=tracer) as (
        chat,
        _,
    ):
        await chat.start()

    (read,) = [s for s in tracer.of(SpanKind.TOOL) if s.spec.name == "greeting_test.identity"]
    assert read.open_stack == ("conversation_start",)
    assert read.spec.metadata == {"mode": "read", "purpose": "greeting_identity"}
    assert read.handle.updates == [{"metadata": {"authenticated": True}}]
    # The customer's name is in the reply only, never in the span's own fields.
    assert "Asha" not in str(read.spec) + str(read.handle.updates)


async def test_an_identity_read_that_fails_marks_its_span_and_the_plain_welcome_is_used(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with greeting_chat(frozen_clock, seeded_ids, verified(frozen_clock), tracer=tracer) as (
        chat,
        _,
    ):

        async def broken(*_: object, **__: object) -> None:
            raise ConnectionError("down")

        greetings = chat.engine.start_conversation._greetings
        greetings._gateway = _Broken(broken)  # type: ignore[assignment]
        opened = await chat.start()

    assert texts(opened.messages).startswith("Hello, welcome to")
    (read,) = [s for s in tracer.of(SpanKind.TOOL) if s.spec.name == "greeting_test.identity"]
    assert read.handle.updates == [{"error": "ConnectionError"}]


class _Broken:
    def __init__(self, call: object) -> None:
        self.call = call
