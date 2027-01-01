"""`accounts.*`: who the customer is."""

from connectors_gpucloud.declare import ACCOUNTS, read_operation
from connectors_gpucloud.models import Account, ApiErrorCode, FindAccountRequest
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class AccountOperations(ApiOperations):
    @read_operation(
        "accounts.find",
        request=FindAccountRequest,
        response=Account,
        freshness=Freshness.SLOW,
        title="Find an account",
        description="Finds the customer's account from a registered email address, a registered "
        "phone number, or an account ID. Returns the company, the contact and the support plan.",
        group=ACCOUNTS,
        identity_inputs=("identifier",),
        business_errors=(ApiErrorCode.NOT_FOUND,),
    )
    async def find_account(
        self, request: FindAccountRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(context, "/v1/accounts/find", query(request))
