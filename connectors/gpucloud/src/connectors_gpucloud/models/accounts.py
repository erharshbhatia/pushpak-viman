"""Customer accounts."""

from enum import StrEnum

from pydantic import Field

from connectors_gpucloud.models.base import GpuCloudModel
from engine.tools.sdk import PII, value_labels


@value_labels({"STARTUP": "Startup", "BUSINESS": "Business", "ENTERPRISE": "Enterprise"})
class SupportPlan(StrEnum):
    STARTUP = "STARTUP"
    BUSINESS = "BUSINESS"
    ENTERPRISE = "ENTERPRISE"


class FindAccountRequest(GpuCloudModel):
    identifier: str = Field(
        title="Email, phone or account ID",
        description="What identifies the customer: the registered email address, the registered "
        "phone number, or an account ID such as AK-1001.",
        min_length=3,
        max_length=254,
        json_schema_extra=PII,
    )


class Account(GpuCloudModel):
    account_id: str
    company: str = Field(title="Company")
    contact_name: str = Field(title="Contact name", json_schema_extra=PII)
    email: str = Field(title="Email", json_schema_extra=PII)
    phone: str = Field(title="Phone", json_schema_extra=PII)
    plan: SupportPlan = Field(title="Support plan")
