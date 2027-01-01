"""`billing.*`: what the account used and what it cost."""

from connectors_gpucloud.declare import BILLING, OF_ACCOUNT, read_operation
from connectors_gpucloud.models import ApiErrorCode, UsageSummary, UsageSummaryRequest
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class BillingOperations(ApiOperations):
    @read_operation(
        "billing.get_usage_summary",
        request=UsageSummaryRequest,
        response=UsageSummary,
        freshness=Freshness.SLOW,
        title="Get usage and cost",
        description="GPU hours and cost of the account for this month so far or for last month, "
        "in total and per GPU type, with the hours that were billed while the GPUs were idle.",
        group=BILLING,
        identity_inputs=OF_ACCOUNT,
        business_errors=(ApiErrorCode.NOT_FOUND,),
    )
    async def get_usage_summary(
        self, request: UsageSummaryRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(
            context,
            f"/v1/accounts/{request.account_id}/usage",
            query(request, exclude=frozenset({"account_id"})),
        )
