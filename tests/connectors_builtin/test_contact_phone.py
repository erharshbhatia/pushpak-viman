"""Turn-scoped phone writes and their platform publication boundary."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest

from connectors_builtin.contact import Contacts
from connectors_builtin.models import SetPhone
from engine.bootstrap import Container, build_container
from engine.channels.port import Delivered, DeliveryFailed, DeliveryResult
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.domain.turn import TurnId
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import OperationContext, RawResponse
from tests.conftest import make_settings
from tests.persistence.contracts.builders import (
    inbound_turn,
    new_id,
    outbound_turn,
    seed_conversation,
    state_record,
)


class Publisher:
    def __init__(self, result: DeliveryResult | None = None) -> None:
        self.result = Delivered() if result is None else result
        self.calls: list[tuple[UUID, str]] = []

    async def publish(self, conversation_id: UUID, mobile: str) -> DeliveryResult:
        self.calls.append((conversation_id, mobile))
        return self.result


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


async def test_phone_is_derived_from_inbound_turn_and_normalized(container: Container) -> None:
    async with container.uow_factory() as uow:
        conversation = await seed_conversation(uow)
        other = await seed_conversation(uow)
        for conv in (conversation, other):
            await uow.conversation_states.create(state_record(conv))
        turn = inbound_turn(conversation)
        await uow.turns.insert_inbound(turn)
        await uow.commit()
    publisher = Publisher()
    contacts = Contacts(
        container.uow_factory, clock=container.clock, tenant_id="default", phone_publisher=publisher
    )
    assert "conversation" not in SetPhone.model_fields
    result = await contacts.set_phone(
        SetPhone(mobile="+91 55500 00001"), OperationContext(turn_id=turn.turn_id)
    )
    assert isinstance(result, RawResponse)
    assert publisher.calls == [(conversation.conversation_id, "915550000001")]
    async with container.uow_factory() as uow:
        stored = await uow.conversation_states.load(conversation.conversation_id)
        untouched = await uow.conversation_states.load(other.conversation_id)
    assert stored is not None
    assert stored.state.contact.phone == "915550000001"
    assert untouched is not None
    assert untouched.state.contact.phone is None


@pytest.mark.parametrize("kind", ["absent", "missing", "outbound", "bad_mobile"])
async def test_invalid_phone_call_does_not_publish(container: Container, kind: str) -> None:
    async with container.uow_factory() as uow:
        conversation = await seed_conversation(uow)
        await uow.conversation_states.create(state_record(conversation))
        turn = outbound_turn(conversation) if kind == "outbound" else inbound_turn(conversation)
        if kind == "outbound":
            await uow.turns.insert_outbound(turn)
        else:
            await uow.turns.insert_inbound(turn)
        await uow.commit()
    turn_id = None if kind == "absent" else TurnId(new_id()) if kind == "missing" else turn.turn_id
    publisher = Publisher()
    contacts = Contacts(
        container.uow_factory, clock=container.clock, tenant_id="default", phone_publisher=publisher
    )
    result = await contacts.set_phone(
        SetPhone(mobile="bad" if kind == "bad_mobile" else "915550000001"),
        OperationContext(turn_id=turn_id),
    )
    assert isinstance(result, ToolError)
    assert result.category is ToolErrorCategory.INVALID_INPUT
    assert publisher.calls == []


async def test_publish_failure_is_transient_and_retry_republishes(container: Container) -> None:
    async with container.uow_factory() as uow:
        conversation = await seed_conversation(uow)
        await uow.conversation_states.create(state_record(conversation))
        turn = inbound_turn(conversation)
        await uow.turns.insert_inbound(turn)
        await uow.commit()
    publisher = Publisher(DeliveryFailed(error="broker unavailable"))
    contacts = Contacts(
        container.uow_factory, clock=container.clock, tenant_id="default", phone_publisher=publisher
    )
    request, context = SetPhone(mobile="915550000001"), OperationContext(turn_id=turn.turn_id)
    result = await contacts.set_phone(request, context)
    assert isinstance(result, ToolError)
    assert result.category is ToolErrorCategory.TRANSIENT
    async with container.uow_factory() as uow:
        stored = await uow.conversation_states.load(conversation.conversation_id)
    assert stored is not None
    assert stored.state.contact.phone == request.mobile
    publisher.result = Delivered()
    assert isinstance(await contacts.set_phone(request, context), RawResponse)
    assert len(publisher.calls) == 2
