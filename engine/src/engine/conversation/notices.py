"""Queues configured notices for delivery to an existing conversation."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.conversation.messages import NoticeDefinition
from engine.domain.conversation import ConversationId
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.response.filters import format_inr
from engine.response.outbox import ReplyWriter

log = get_logger(__name__)


class ConversationNotice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    notice_id: UUID
    conversation_id: UUID
    amount: Decimal | None = Field(default=None, gt=0)


class ConversationNotices:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        writer: ReplyWriter,
        tenant_id: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._writer = writer
        self._tenant_id = tenant_id

    async def announce(
        self, *, name: str, definition: NoticeDefinition, notice: ConversationNotice
    ) -> bool:
        """Queue a notice once for its ID. Return False for an unknown conversation."""
        text = (
            definition.text
            if notice.amount is None
            else definition.text_with_amount.format(amount=format_inr(notice.amount))
        )
        async with self._uow_factory() as uow:
            conversation = await uow.conversations.get(ConversationId(notice.conversation_id))
            if conversation is None or conversation.tenant_id != self._tenant_id:
                log.warning(
                    "conversation_notice.unknown_conversation",
                    name=name,
                    notice_id=str(notice.notice_id),
                )
                return False
            await self._writer.write(
                uow,
                conversation_id=conversation.conversation_id,
                channel=conversation.channel,
                messages=[OutboundMessage(text=text, delivery_key=f"{name}:{notice.notice_id}")],
            )
            await uow.commit()
        log.info("conversation_notice.queued", name=name, notice_id=str(notice.notice_id))
        return True
