"""GPU instances: inventory, health telemetry and events."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import AccountId, GpuCloudModel, InstanceId
from engine.tools.sdk import value_labels


@value_labels({"H100": "NVIDIA H100", "A100": "NVIDIA A100", "L40S": "NVIDIA L40S"})
class GpuType(StrEnum):
    H100 = "H100"
    A100 = "A100"
    L40S = "L40S"


@value_labels(
    {
        "RUNNING": "Running",
        "DEGRADED": "Running with problems",
        "RESTARTING": "Restarting",
        "UNREACHABLE": "Not reachable",
        "STOPPED": "Stopped",
    }
)
class InstanceStatus(StrEnum):
    RUNNING = "RUNNING"
    DEGRADED = "DEGRADED"
    RESTARTING = "RESTARTING"
    UNREACHABLE = "UNREACHABLE"
    STOPPED = "STOPPED"


@value_labels({"INFO": "Information", "WARNING": "Warning", "CRITICAL": "Critical"})
class EventSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class Instance(GpuCloudModel):
    instance_id: str
    name: str = Field(title="Name")
    gpu_type: GpuType = Field(title="GPU type")
    gpu_count: int = Field(title="Number of GPUs")
    region: str = Field(title="Region")
    status: InstanceStatus = Field(title="Status")


class GpuHealth(GpuCloudModel):
    """One GPU's latest telemetry sample."""

    index: int = Field(description="Position of the GPU in the instance, from 0")
    utilisation_pct: int = Field(ge=0, le=100, title="Utilisation %")
    memory_used_pct: int = Field(ge=0, le=100, title="Memory used %")
    temperature_c: int = Field(title="Temperature °C")
    thermal_throttling: bool = Field(description="The GPU lowered its clocks because of heat")
    ecc_corrected: int = Field(ge=0, description="Corrected memory errors in the last 24 hours")
    ecc_uncorrected: int = Field(
        ge=0, description="Uncorrected memory errors in the last 24 hours; any is serious"
    )


class XidError(GpuCloudModel):
    """An NVIDIA driver error ("Xid") found in the instance's kernel log."""

    code: int = Field(description="The Xid code, e.g. 79 (the GPU fell off the bus)")
    gpu_index: int
    meaning: str
    occurred_at: datetime


class InstanceHealth(GpuCloudModel):
    instance_id: str
    status: InstanceStatus
    observed_at: datetime
    average_utilisation_pct: int
    max_temperature_c: int
    max_safe_temperature_c: int = Field(description="Above this the GPU protects itself")
    thermal_throttling: bool = Field(description="At least one GPU is throttling because of heat")
    ecc_uncorrected_total: int
    xid_error_count: int
    gpus: list[GpuHealth]
    xid_errors: list[XidError]


class InstanceEventsRequest(GpuCloudModel):
    account_id: AccountId
    instance_id: InstanceId
    hours: int = Field(
        default=24,
        ge=1,
        le=168,
        title="Hours to look back",
        description="How many hours of events to return, up to 168 (7 days).",
    )


class InstanceEvent(GpuCloudModel):
    event_id: str
    instance_id: str
    severity: EventSeverity
    kind: str = Field(description="A short code, e.g. THERMAL_THROTTLE or DRIVER_ERROR")
    message: str
    occurred_at: datetime
