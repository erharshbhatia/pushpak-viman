"""`ConversationValues.opening_chat`: the session a traversal's notice is filed under is
the one of the inbound turn that ended it, else of the opening conversation's last processed
inbound turn."""

import json
from dataclasses import replace
from datetime import timedelta

from engine.bootstrap import build_container
from engine.channels.kafka.contract import parse_inbound
from engine.conversation.turn_gateway import GatewaySettings, InboundMessage, TurnGateway
from engine.conversation.wake_context import ConversationValues
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId
from engine.domain.ids import UuidV7Generator
from engine.domain.turn import TurnId
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.port import OpeningChat
from tests.conftest import make_settings
from tests.persistence.contracts.builders import case, traversal

FIRST_SESSION = "019ad2c4-0000-7000-8000-0000008f3a1c"
NEXT_SESSION = "019ad2c4-0000-7000-8000-0000008f3a2d"


def _platform(message_id: str, user: str, session: str) -> InboundMessage:
    message = parse_inbound(
        json.dumps(
            {
                "messageId": message_id,
                "userId": user,
                "sessionId": session,
                "channel": "WEB",
                "address": "guest",
                "content": {"type": "TEXT", "text": "hello"},
            }
        ).encode(),
        {},
        {"WEB": "webchat"},
    )
    assert isinstance(message, InboundMessage)
    return message


async def _processed(
    uow: UnitOfWork, conversation_id: ConversationId, turn_id: TurnId, clock: FrozenClock
) -> None:
    """What the conversation manager saves after the wake: the last processed turn."""
    now = clock.now()
    leased = await uow.conversation_states.acquire_lease(
        conversation_id, owner="test", until=now + timedelta(seconds=30), now=now
    )
    assert leased is not None
    await uow.conversation_states.save(
        conversation_id,
        leased.state.model_copy(update={"last_turn_id": turn_id}),
        expected_version=leased.version,
        owner="test",
        now=now,
    )
    await uow.conversation_states.release_lease(conversation_id, owner="test")


async def test_the_ending_turns_session_wins_over_the_last_saved_one(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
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
    user = "abcdefab-cdef-4abc-8def-abcdefabcdef"
    chat = ConversationValues()
    try:
        first = await gateway.accept(
            _platform("cdefabcd-efab-4cde-8fab-cdefabcdefa1", user, FIRST_SESSION)
        )
        cid = first.conversation.conversation_id
        run = replace(traversal(case().case_id), origin_conversation_id=cid)
        opened = OpeningChat(conversation_id=cid, channel="webchat")
        async with container.uow_factory() as uow:
            # The journey ends on the conversation's first turn, before any state was saved.
            assert await chat.opening_chat(uow, run, first.turn.turn_id) == replace(
                opened, turn_session_id=FIRST_SESSION
            )
            assert await chat.opening_chat(uow, run, None) == opened
            await _processed(uow, cid, first.turn.turn_id, frozen_clock)
            await uow.commit()

        frozen_clock.advance(timedelta(minutes=1))
        later = await gateway.accept(
            _platform("cdefabcd-efab-4cde-8fab-cdefabcdefa2", user, NEXT_SESSION)
        )
        other = await gateway.accept(
            _platform(
                "cdefabcd-efab-4cde-8fab-cdefabcdefa3",
                "bcdefabc-defa-4bcd-8efa-bcdefabcdefa",
                NEXT_SESSION,
            )
        )
        assert later.conversation.conversation_id == cid
        assert other.conversation.conversation_id != cid
        async with container.uow_factory() as uow:
            # Ended on the first turn of a new chat session: filed under that session.
            assert await chat.opening_chat(uow, run, later.turn.turn_id) == replace(
                opened, turn_session_id=NEXT_SESSION
            )
            # A background wake, or a turn in another conversation: the last processed turn.
            for turn_id in (None, other.turn.turn_id):
                assert await chat.opening_chat(uow, run, turn_id) == replace(
                    opened, turn_session_id=FIRST_SESSION
                )
            assert (
                await chat.opening_chat(
                    uow, replace(run, origin_conversation_id=None), later.turn.turn_id
                )
                == OpeningChat()
            )
    finally:
        await container.aclose()
