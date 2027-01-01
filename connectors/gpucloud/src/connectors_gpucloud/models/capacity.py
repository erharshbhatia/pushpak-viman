"""GPU capacity per region, and each account's quotas."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import AccountId, GpuCloudModel
from connectors_gpucloud.models.instances import GpuType
from engine.tools.sdk import value_labels


@value_labels({"AVAILABLE": "Available", "LIMITED": "Limited", "FULL": "Full"})
class CapacityLevel(StrEnum):
    AVAILABLE = "AVAILABLE"
    LIMITED = "LIMITED"
    FULL = "FULL"


class CapacityRequest(GpuCloudModel):
    gpu_type: GpuType | None = Field(
        default=None, title="GPU type", description="Only this GPU type. Empty: every type."
    )
    region: str | None = Field(
        default=None,
        title="Region",
        description="Only this region, such as mumbai-1. Empty: every region.",
    )


class GpuCapacity(GpuCloudModel):
    gpu_type: GpuType
    region: str
    available_gpus: int
    level: CapacityLevel


class Quota(GpuCloudModel):
    """How many GPUs of one type an account may run in one region."""

    quota_id: str
    gpu_type: GpuType
    region: str
    limit: int
    in_use: int


@value_labels({"UNDER_REVIEW": "Under review", "APPROVED": "Approved", "DECLINED": "Declined"})
class QuotaRequestStatus(StrEnum):
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"


class QuotaIncreaseRequest(GpuCloudModel):
    account_id: AccountId
    quota_id: str = Field(
        title="Quota", description="The quota to raise, from the account's list of quotas."
    )
    requested_limit: int = Field(
        ge=1, le=1024, title="New limit", description="The total number of GPUs wanted."
    )
    reason: str = Field(
        title="Reason",
        description="What the extra GPUs are for, in the customer's own words.",
        min_length=1,
        max_length=500,
    )


class QuotaIncrease(GpuCloudModel):
    request_id: str
    quota_id: str
    current_limit: int
    requested_limit: int
    status: QuotaRequestStatus
    created_at: datetime
