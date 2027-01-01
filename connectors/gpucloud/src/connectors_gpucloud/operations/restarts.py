"""`instances.restart`: accepted at once, finished later by a signed callback.

The restart interrupts the customer's jobs, so sending it twice is never harmless. When the
outcome is unknown (the reply was lost), `reconcile_restart` asks the API for the operation
created under the same idempotency key: found means it was accepted, `NOT_FOUND` means it
never was, and anything else leaves it unknown for the workflow to hand to a person.
"""

from connectors_gpucloud.declare import INSTANCES, write_operation
from connectors_gpucloud.models import ApiErrorCode, InstanceOperation, RestartInstanceRequest
from connectors_gpucloud.operations.base import ApiOperations
from connectors_gpucloud.operations.instances import instance_path
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import Callback, OperationContext, OperationOutcome

INSTANCE_OPERATION_SOURCE = "instance_operation"
"""The event source of the callback (`config/event_sources.yaml`)."""


class RestartOperations(ApiOperations):
    @write_operation(
        "instances.restart",
        request=RestartInstanceRequest,
        response=InstanceOperation,
        title="Restart an instance",
        description="Restarts one GPU instance. Running jobs stop. The restart takes a few "
        "minutes; an update arrives when it finishes or fails.",
        group=INSTANCES,
        identity_inputs=("account_id", "instance_id"),
        business_errors=(
            ApiErrorCode.NOT_FOUND,
            ApiErrorCode.OPERATION_IN_PROGRESS,
            ApiErrorCode.INSTANCE_STOPPED,
        ),
        reconcile="reconcile_restart",
        callbacks=(Callback(source=INSTANCE_OPERATION_SOURCE, reference="operation_id"),),
    )
    async def restart_instance(
        self, request: RestartInstanceRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._write_own(
            context,
            f"{instance_path(request.account_id, request.instance_id)}/restart",
            {"reason": request.reason},
        )

    async def reconcile_restart(
        self, request: RestartInstanceRequest, context: OperationContext
    ) -> OperationOutcome:
        if context.idempotency_key is None:
            return ToolError(ToolErrorCategory.UNKNOWN_OUTCOME, message="no key to look up")
        # Asked by the engine itself, also when recovering without a chat: no customer is named,
        # and the key finds only the restart this same request may have started.
        return await self._api.read(
            f"/v1/accounts/{request.account_id}/operations/by-key",
            {"idempotency_key": context.idempotency_key},
        )
