"""`capacity.*` and `quotas.*`: how many GPUs there are, and how many an account may run."""

from connectors_gpucloud.declare import (
    CAPACITY,
    OF_ACCOUNT,
    PUBLIC,
    read_operation,
    write_operation,
)
from connectors_gpucloud.models import (
    AccountRequest,
    ApiErrorCode,
    CapacityRequest,
    GpuCapacity,
    Quota,
    QuotaIncrease,
    QuotaIncreaseRequest,
)
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class CapacityOperations(ApiOperations):
    @read_operation(
        "capacity.list",
        request=CapacityRequest,
        response=list[GpuCapacity],
        freshness=Freshness.NEAR,
        title="Check free GPU capacity",
        description="How many GPUs are free right now, by GPU type and region. It is about the "
        "data centre, not about what the account is allowed to run (see the account's quotas).",
        group=CAPACITY,
        identity_inputs=PUBLIC,
    )
    async def list_capacity(
        self, request: CapacityRequest, _: OperationContext
    ) -> OperationOutcome:
        return await self._api.read("/v1/capacity", query(request))

    @read_operation(
        "quotas.list",
        request=AccountRequest,
        response=list[Quota],
        freshness=Freshness.NEAR,
        title="List the account's GPU quotas",
        description="How many GPUs of each type the account may run in each region, and how many "
        "it runs now. Use it when a customer cannot start another GPU.",
        group=CAPACITY,
        identity_inputs=OF_ACCOUNT,
        business_errors=(ApiErrorCode.NOT_FOUND,),
    )
    async def list_quotas(
        self, request: AccountRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(context, f"/v1/accounts/{request.account_id}/quotas")

    @write_operation(
        "quotas.request_increase",
        request=QuotaIncreaseRequest,
        response=QuotaIncrease,
        title="Ask for a higher GPU quota",
        description="Sends a request to raise one GPU quota to the capacity team, who review it. "
        "The limit does not change until they approve it.",
        group=CAPACITY,
        identity_inputs=("account_id", "quota_id", "requested_limit"),
        business_errors=(
            ApiErrorCode.NOT_FOUND,
            ApiErrorCode.REQUEST_ALREADY_OPEN,
            ApiErrorCode.LIMIT_NOT_HIGHER,
        ),
    )
    async def request_quota_increase(
        self, request: QuotaIncreaseRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._write_own(
            context,
            f"/v1/accounts/{request.account_id}/quota-requests",
            request.model_dump(mode="json", exclude={"account_id"}),
        )
