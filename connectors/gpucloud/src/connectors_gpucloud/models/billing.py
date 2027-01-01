"""Usage and cost."""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import AccountId, GpuCloudModel
from connectors_gpucloud.models.instances import GpuType
from engine.tools.sdk import value_labels


@value_labels({"CURRENT_MONTH": "This month so far", "LAST_MONTH": "Last month"})
class UsagePeriod(StrEnum):
    CURRENT_MONTH = "CURRENT_MONTH"
    LAST_MONTH = "LAST_MONTH"


class UsageSummaryRequest(GpuCloudModel):
    account_id: AccountId
    period: UsagePeriod = Field(
        default=UsagePeriod.CURRENT_MONTH,
        title="Period",
        description="This month so far, or the whole of last month.",
    )


class UsageLine(GpuCloudModel):
    gpu_type: GpuType
    gpu_hours: Decimal
    hourly_rate: Decimal = Field(description="Rupees for one GPU for one hour")
    cost: Decimal


class UsageSummary(GpuCloudModel):
    account_id: str
    period: UsagePeriod
    period_start: date
    period_end: date
    gpu_hours: Decimal
    idle_gpu_hours: Decimal = Field(
        description="GPU hours below 5 % utilisation; they are billed like any other"
    )
    total_cost: Decimal = Field(description="Rupees, before tax")
    currency: str
    lines: list[UsageLine]
