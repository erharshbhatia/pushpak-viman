"""Support tickets and feedback."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import (
    ACCOUNT_ID_PATTERN,
    INSTANCE_ID_PATTERN,
    AccountId,
    GpuCloudModel,
)
from engine.tools.sdk import PII, value_labels


@value_labels(
    {
        "HARDWARE": "Hardware",
        "PERFORMANCE": "Performance",
        "NETWORK": "Network",
        "BILLING": "Billing",
        "SAFETY": "Safety",
        "OTHER": "Something else",
    }
)
class TicketCategory(StrEnum):
    HARDWARE = "HARDWARE"
    PERFORMANCE = "PERFORMANCE"
    NETWORK = "NETWORK"
    BILLING = "BILLING"
    SAFETY = "SAFETY"
    OTHER = "OTHER"


@value_labels({"NORMAL": "Normal", "HIGH": "High", "URGENT": "Urgent"})
class TicketPriority(StrEnum):
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


@value_labels(
    {
        "OPEN": "Open",
        "IN_PROGRESS": "Being worked on",
        "WAITING_FOR_CUSTOMER": "Waiting for you",
        "RESOLVED": "Resolved",
    }
)
class TicketStatus(StrEnum):
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    WAITING_FOR_CUSTOMER = "WAITING_FOR_CUSTOMER"
    RESOLVED = "RESOLVED"


class CreateTicketRequest(GpuCloudModel):
    account_id: AccountId
    instance_id: str | None = Field(
        default=None,
        title="Instance ID",
        description="The GPU instance the ticket is about, if it is about one.",
        pattern=INSTANCE_ID_PATTERN,
    )
    category: TicketCategory = Field(title="Category", description="What the ticket is about.")
    priority: TicketPriority = Field(
        default=TicketPriority.NORMAL, title="Priority", description="How urgent it is."
    )
    subject: str = Field(
        title="Subject", description="One line for the support team.", min_length=1, max_length=200
    )
    details: str = Field(
        title="Details",
        description="What happened and what was checked.",
        min_length=1,
        max_length=4000,
        json_schema_extra=PII,
    )


class TicketRequest(GpuCloudModel):
    account_id: AccountId
    ticket_id: str = Field(
        title="Ticket number",
        description="The support ticket, such as TCK-000001.",
        pattern=r"^TCK-\d{6}$",
    )


class Ticket(GpuCloudModel):
    ticket_id: str
    account_id: str
    instance_id: str | None = None
    category: TicketCategory
    priority: TicketPriority
    subject: str
    status: TicketStatus
    created_at: datetime
    updated_at: datetime
    last_update: str | None = Field(default=None, description="The team's latest note")


class FeedbackRequest(GpuCloudModel):
    account_id: str | None = Field(
        default=None,
        title="Account ID",
        description="The customer's account, when it is known.",
        pattern=ACCOUNT_ID_PATTERN,
    )
    topic: str = Field(
        title="Topic", description="What the feedback is about.", min_length=1, max_length=80
    )
    rating: int = Field(ge=1, le=5, title="Rating", description="From 1 (poor) to 5 (excellent).")
    comment: str | None = Field(
        default=None,
        title="Comment",
        description="The customer's own words, if any.",
        max_length=1000,
        json_schema_extra=PII,
    )


class FeedbackSaved(GpuCloudModel):
    feedback_id: str
