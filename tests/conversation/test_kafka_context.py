"""Platform metadata, contact identity, deduplication and graph phone values."""

import json
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest

from engine.bootstrap import build_container
from engine.channels.kafka.contract import parse_inbound
from engine.conversation.turn_gateway import GatewaySettings, InboundMessage, TurnGateway
from engine.conversation.wake_context import ConversationValues
from engine.domain.clock import FrozenClock
from engine.domain.contact import ContactChannel, ContactId
from engine.domain.ids import UuidV7Generator
from engine.domain.turn import Turn
from engine.expr.unknown import UNKNOWN
from tests.conftest import make_settings
from tests.persistence.contracts.builders import case, traversal


@pytest.mark.parametrize("mobile", [None, "445550000001"])
@pytest.mark.parametrize("via_platform", [False, True])
async def test_gateway_metadata_dedupe_and_wake_contact(
    frozen_clock: FrozenClock,
    seeded_ids: UuidV7Generator,
    mobile: str | None,
    via_platform: bool,
) -> None:
    container = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    gateway = TurnGateway(
        uow_factory=container.uow_factory,
        clock=frozen_clock,
        ids=seeded_ids,
        settings=GatewaySettings(
            tenant_id="default", lease_ttl=timedelta(seconds=30), coalesce_window=timedelta(0)
        ),
    )
    user_key = "abcdefab-cdef-4abc-8def-abcdefabcdef"
    session = "019ad2c4-0000-7000-8000-0000008f3a1c"
    if via_platform:
        message = parse_inbound(
            json.dumps(
                {
                    "messageId": "cdefabcd-efab-4cde-8fab-cdefabcdefab",
                    "userId": user_key.upper(),
                    "sessionId": session.upper(),
                    "channel": "WEB",
                    "address": "guest",
                    "content": {"type": "TEXT", "text": "hello", "userId": "ignored"},
                    "mobileNumber": mobile,
                }
            ).encode(),
            {},
            {"WEB": "webchat"},
        )
        assert isinstance(message, InboundMessage)
    else:
        message = InboundMessage(
            channel="webchat",
            user_key=user_key,
            channel_msg_id="m1",
            text="hello",
            contact_channel="WEB",
            mobile=mobile,
        )
    try:
        accepted = await gateway.accept(message)
        duplicate = await gateway.accept(replace(message, mobile="445559999999"))
        assert accepted.created
        assert not duplicate.created
        assert accepted.turn.turn_id == duplicate.turn.turn_id
        assert accepted.turn.content.get("meta") == (message.metadata or None)
        cid = accepted.conversation.conversation_id
        async with container.uow_factory() as uow:
            contact = await uow.contacts.get(ContactId(accepted.conversation.contact_id))
            assert contact is not None
            assert contact.channel is ContactChannel.WEB
            stored = await uow.conversation_states.load(cid)
            assert stored is not None
            assert stored.state.contact.phone == mobile
            assert stored.state.contact.contact_channel is ContactChannel.WEB
            current = replace(traversal(case().case_id), origin_conversation_id=cid)
            conversation_values = ConversationValues()
            view = await conversation_values.load(uow, current, Turn(id=accepted.turn.turn_id))
            assert view.contact == stored.state.contact
            assert view.contact.user_key == user_key
            assert view.caller_address == (mobile or user_key)
            values = view.values
            assert isinstance(values, dict)
            expected_contact = {
                "id": str(contact.contact_id),
                "mobile": mobile or user_key,
                "channel": "webchat",
            }
            if via_platform:
                expected_contact["channel_user_id"] = user_key
            assert values["contact"] == expected_contact
            # The platform's session of this turn, for connectors only.
            assert view.turn_session_id == (session if via_platform else None)
            assert "turn_session_id" not in values

            # A later conversation of the traversal (not its opening one) gets no
            # session, the same rule as `contact`.
            resumed = replace(current, origin_conversation_id=UUID(int=1))
            resumed_view = await conversation_values.load(
                uow, resumed, Turn(id=accepted.turn.turn_id)
            )
            assert resumed_view.values == values
            assert resumed_view.contact is None
            # Whoever is served now is still known, for connectors to decide access by.
            assert resumed_view.caller_address == view.caller_address
            assert resumed_view.turn_session_id is None

            missing = await conversation_values.load(uow, traversal(case().case_id), None)
            assert missing.values is UNKNOWN
            assert missing.contact is None
            assert missing.turn_session_id is None

            now = frozen_clock.now()
            leased = await uow.conversation_states.acquire_lease(
                cid, owner="test", until=now + timedelta(seconds=30), now=now
            )
            assert leased is not None
            await uow.conversation_states.save(
                cid,
                leased.state.model_copy(update={"last_turn_id": accepted.turn.turn_id}),
                expected_version=leased.version,
                owner="test",
                now=now,
            )
            await uow.commit()
        async with container.uow_factory() as uow:
            assert await conversation_values.load(uow, current, None) == view
    finally:
        await container.aclose()
