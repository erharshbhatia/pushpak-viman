"""`instances.*` reads: inventory, telemetry, events and the progress of an operation."""

from connectors_gpucloud.declare import INSTANCES, OF_ACCOUNT, read_operation
from connectors_gpucloud.models import (
    AccountRequest,
    ApiErrorCode,
    Instance,
    InstanceEvent,
    InstanceEventsRequest,
    InstanceHealth,
    InstanceOperation,
    InstanceRequest,
    OperationRequest,
)
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome

_NOT_FOUND = (ApiErrorCode.NOT_FOUND,)
_IN_PATH = frozenset({"account_id", "instance_id"})


def instance_path(account_id: str, instance_id: str) -> str:
    return f"/v1/accounts/{account_id}/instances/{instance_id}"


class InstanceOperations(ApiOperations):
    @read_operation(
        "instances.list",
        request=AccountRequest,
        response=list[Instance],
        freshness=Freshness.NEAR,
        title="List the account's GPU instances",
        description="Every GPU instance of the account with its GPU type, number of GPUs, region "
        "and current status. Use it to see what the customer runs or whether several instances "
        "have a problem at the same time.",
        group=INSTANCES,
        identity_inputs=OF_ACCOUNT,
        business_errors=_NOT_FOUND,
    )
    async def list_instances(
        self, request: AccountRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(context, f"/v1/accounts/{request.account_id}/instances")

    @read_operation(
        "instances.get_health",
        request=InstanceRequest,
        response=InstanceHealth,
        freshness=Freshness.REALTIME,
        title="Check an instance's GPU health",
        description="Live telemetry of one instance, per GPU: utilisation, memory, temperature, "
        "thermal throttling, corrected and uncorrected ECC memory errors, and NVIDIA Xid driver "
        "errors. Use it first when an instance is slow, unreachable or failing jobs.",
        group=INSTANCES,
        identity_inputs=OF_ACCOUNT,
        business_errors=_NOT_FOUND,
    )
    async def get_health(
        self, request: InstanceRequest, context: OperationContext
    ) -> OperationOutcome:
        path = instance_path(request.account_id, request.instance_id)
        return await self._read_own(context, f"{path}/health")

    @read_operation(
        "instances.list_events",
        request=InstanceEventsRequest,
        response=list[InstanceEvent],
        freshness=Freshness.NEAR,
        title="List recent events of an instance",
        description="What happened on one instance in the last hours, newest first: restarts, "
        "driver errors, throttling, lost network. Use it to find when a problem began and what "
        "came before it.",
        group=INSTANCES,
        identity_inputs=OF_ACCOUNT,
        business_errors=_NOT_FOUND,
    )
    async def list_events(
        self, request: InstanceEventsRequest, context: OperationContext
    ) -> OperationOutcome:
        path = instance_path(request.account_id, request.instance_id)
        return await self._read_own(context, f"{path}/events", query(request, exclude=_IN_PATH))

    @read_operation(
        "instances.get_operation",
        request=OperationRequest,
        response=InstanceOperation,
        freshness=Freshness.REALTIME,
        title="Check how a restart is going",
        description="Whether a restart that was already requested is in progress, finished or "
        "failed. Needs the operation ID the restart returned.",
        group=INSTANCES,
        identity_inputs=OF_ACCOUNT,
        business_errors=_NOT_FOUND,
    )
    async def get_operation(
        self, request: OperationRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._read_own(
            context, f"/v1/accounts/{request.account_id}/operations/{request.operation_id}", {}
        )
