"""Incidents that affect a whole region."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import GpuCloudModel
from connectors_gpucloud.models.instances import GpuType
from engine.tools.sdk import value_labels


@value_labels({"MINOR": "Minor", "MAJOR": "Major", "CRITICAL": "Critical"})
class IncidentSeverity(StrEnum):
    MINOR = "MINOR"
    MAJOR = "MAJOR"
    CRITICAL = "CRITICAL"


@value_labels(
    {"INVESTIGATING": "Investigating", "IDENTIFIED": "Cause found", "MONITORING": "Monitoring"}
)
class IncidentStatus(StrEnum):
    INVESTIGATING = "INVESTIGATING"
    IDENTIFIED = "IDENTIFIED"
    MONITORING = "MONITORING"


class ActiveIncidentsRequest(GpuCloudModel):
    region: str | None = Field(
        default=None,
        title="Region",
        description="Only incidents in this region, such as mumbai-1. Empty: every region.",
    )


class Incident(GpuCloudModel):
    incident_id: str
    region: str
    title: str
    summary: str
    severity: IncidentSeverity
    status: IncidentStatus
    affected_gpu_types: list[GpuType]
    started_at: datetime
    next_update_at: datetime | None = None
