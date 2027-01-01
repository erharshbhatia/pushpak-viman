"""The harness's `ChatPort` over the engine's conversation use cases: `StartConversation`
to open a conversation, `HandleTurn` for every customer message, in this process."""

from engine.bootstrap import ConversationEngine
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from simulator.harness.world import Contact


class EngineChat:
    def __init__(self, engine: ConversationEngine, ids: IdGenerator) -> None:
        self._engine = engine
        self._ids = ids

    async def open(self, contact: Contact, *, new: bool) -> ConversationId:
        started = await self._engine.start_conversation(
            channel=contact.channel, user_key=contact.user_key, new=new
        )
        return ConversationId(started.conversation_id)

    async def send(
        self, contact: Contact, *, text: str | None = None, button: str | None = None
    ) -> ConversationId:
        reply = await self._engine.handle_turn(
            InboundMessage(
                channel=contact.channel,
                user_key=contact.user_key,
                channel_msg_id=f"sim-{self._ids.new().hex}",
                text=text,
                button=button,
            )
        )
        return ConversationId(reply.conversation_id)
