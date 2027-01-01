"""`engine.contact.link_customer` over `ContactRepository` (ID-7: remember confirmed links)."""

from uuid import UUID

from connectors_builtin.models import LinkCustomer, SetPhone
from engine.channels.port import ContactPhonePublisher, Delivered
from engine.domain.case import CaseId
from engine.domain.clock import Clock
from engine.domain.contact import ContactId, LinkSource
from engine.domain.conversation import TurnDirection
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import NotFound
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import OperationContext, OperationOutcome, RawResponse

log = get_logger(__name__)


class Contacts:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Clock,
        tenant_id: str,
        phone_publisher: ContactPhonePublisher | None = None,
    ) -> None:
        self._phone_publisher = phone_publisher
        self._uow_factory = uow_factory
        self._clock = clock
        self._tenant_id = tenant_id

    async def link_customer(
        self, request: LinkCustomer, context: OperationContext
    ) -> OperationOutcome:
        try:
            contact_id = ContactId(UUID(request.contact))
        except ValueError:
            return ToolError(ToolErrorCategory.INVALID_INPUT, message="contact is not an id")
        try:
            async with self._uow_factory() as uow:
                await uow.contacts.link_customer(
                    contact_id,
                    request.customer_ref,
                    tenant_id=self._tenant_id,
                    source=LinkSource.CUSTOMER_CONFIRMED,
                    now=self._clock.now(),
                )
                await self._confirm(uow, context, contact_id, request.customer_ref)
                await uow.commit()
        except NotFound:
            return ToolError(
                ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND", message="no such contact"
            )
        return RawResponse(data=None)

    async def _confirm(
        self, uow: UnitOfWork, context: OperationContext, contact_id: ContactId, ref: str
    ) -> None:
        if context.case_id is None:
            return
        case = await uow.cases.set_customer_if_unset(CaseId(context.case_id), customer_ref=ref)
        if case is None:
            return
        if case.customer_ref != ref:
            log.info("case.confirmation_mismatch", case_id=str(case.case_id))
        if context.turn_id is None:
            return
        turn = await uow.turns.get(context.turn_id)
        if turn is None or turn.direction is not TurnDirection.IN or turn.processed_at is not None:
            return
        conversation = await uow.conversations.get(turn.conversation_id)
        if conversation is not None and conversation.contact_id == contact_id:
            await uow.conversation_states.confirm_customer(
                turn.conversation_id, ref, now=self._clock.now()
            )

    async def set_phone(self, request: SetPhone, context: OperationContext) -> OperationOutcome:
        """Record the mobile number on the conversation's contact (`conversation.contact.mobile`
        resolves to it) and tell the platform when the channel has a session for it. The number
        may be what the customer typed, so it never becomes the address connectors decide access
        by (`ContactInfo.verified_address`)."""
        if context.turn_id is None:
            return ToolError(ToolErrorCategory.INVALID_INPUT, message="an inbound turn is required")
        mobile = "".join(ch for ch in request.mobile if ch.isdigit())
        if not 7 <= len(mobile) <= 15:
            return ToolError(ToolErrorCategory.INVALID_INPUT, message="mobile is not a number")
        try:
            async with self._uow_factory() as uow:
                turn = await uow.turns.get(context.turn_id)
                if turn is None or turn.direction is not TurnDirection.IN:
                    return ToolError(
                        ToolErrorCategory.INVALID_INPUT, message="an inbound turn is required"
                    )
                conversation_id = turn.conversation_id
                await uow.conversation_states.set_contact_phone(conversation_id, mobile)
                await uow.commit()
        except NotFound:
            return ToolError(
                ToolErrorCategory.NOT_FOUND,
                business_reason="NOT_FOUND",
                message="no such conversation",
            )
        if self._phone_publisher is not None:
            published = await self._phone_publisher.publish(conversation_id, mobile)
            if not isinstance(published, Delivered):
                return ToolError(ToolErrorCategory.TRANSIENT, message=published.error)
        return RawResponse(data=None)
