"""Instance operations: a restart, its progress, and the callback that ends it."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import AccountId, GpuCloudModel, InstanceId
from engine.tools.sdk import value_labels


@value_labels({"RESTART": "Restart"})
class OperationKind(StrEnum):
    RESTART = "RESTART"


@value_labels({"IN_PROGRESS": "In progress", "SUCCEEDED": "Finished", "FAILED": "Failed"})
class OperationStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


FINAL_STATUSES = (OperationStatus.SUCCEEDED, OperationStatus.FAILED)
"""The statuses a callback reports; an operation never leaves them."""


class RestartInstanceRequest(GpuCloudModel):
    account_id: AccountId
    instance_id: InstanceId
    reason: str = Field(
        title="Reason",
        description="Why the restart is needed, for the data-centre team.",
        min_length=1,
        max_length=500,
    )


class OperationRequest(GpuCloudModel):
    account_id: AccountId
    operation_id: str = Field(
        title="Operation ID",
        description="The operation a restart returned, such as op-000001.",
        pattern=r"^op-\d{6}$",
    )


class InstanceOperation(GpuCloudModel):
    operation_id: str
    instance_id: str
    kind: OperationKind
    status: OperationStatus
    requested_at: datetime
    finished_at: datetime | None = None
    detail: str | None = Field(default=None, description="Why it failed, when it did")


class InstanceOperationEvent(GpuCloudModel):
    """Signed callback (`POST /v1/webhooks/instance_operation`): the operation finished.
    Every delivery of one final status carries the same `event_id`."""

    event_id: str
    operation_id: str
    instance_id: str
    status: OperationStatus
    occurred_at: datetime
    detail: str | None = None
