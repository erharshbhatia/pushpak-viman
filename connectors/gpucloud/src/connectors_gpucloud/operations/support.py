"""`tickets.*` and `feedback.*`."""

from connectors_gpucloud.declare import OF_ACCOUNT, SUPPORT, read_operation, write_operation
from connectors_gpucloud.models import (
    ApiErrorCode,
    CreateTicketRequest,
    FeedbackRequest,
    FeedbackSaved,
    Ticket,
    TicketRequest,
)
from connectors_gpucloud.operations.base import ApiOperations
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class SupportOperations(ApiOperations):
    @read_operation(
        "tickets.get",
        request=TicketRequest,
        response=Ticket,
        freshness=Freshness.NEAR,
        title="Check a support ticket",
        description="The status, priority and latest note of one support ticket of the account. "
        "Needs the ticket number.",
        group=SUPPORT,
        identity_inputs=OF_ACCOUNT,
        business_errors=(ApiErrorCode.NOT_FOUND,),
    )
    async def get_ticket(
        self, request: TicketRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(
            context, f"/v1/accounts/{request.account_id}/tickets/{request.ticket_id}", {}
        )

    @write_operation(
        "tickets.create",
        request=CreateTicketRequest,
        response=Ticket,
        title="Open a support ticket",
        description="Opens a ticket for the support engineers and returns its number.",
        group=SUPPORT,
        identity_inputs=("account_id", "instance_id", "category"),
        business_errors=(ApiErrorCode.NOT_FOUND,),
    )
    async def create_ticket(
        self, request: CreateTicketRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._write_own(
            context,
            f"/v1/accounts/{request.account_id}/tickets",
            request.model_dump(mode="json", exclude={"account_id"}),
        )

    @write_operation(
        "feedback.submit",
        request=FeedbackRequest,
        response=FeedbackSaved,
        title="Save the customer's feedback",
        description="Saves a rating from 1 to 5 and an optional comment.",
        group=SUPPORT,
        identity_inputs=("account_id", "topic"),
    )
    async def submit_feedback(
        self, request: FeedbackRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._api.write(
            "/v1/feedback",
            request.model_dump(mode="json"),
            idempotency_key=context.idempotency_key,
            customer=context.caller_address,
        )
