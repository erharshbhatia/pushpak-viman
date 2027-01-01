"""Base model of every Akasha Compute contract, and the shared request fields.

Contracts are immutable and refuse unknown fields, so a drift between the connector and the
mock API fails loudly instead of being ignored.
"""

from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field


class GpuCloudModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


ACCOUNT_ID_PATTERN: Final = r"^AK-\d{4}$"
INSTANCE_ID_PATTERN: Final = r"^[a-z0-9][a-z0-9-]{0,63}$"

AccountId = Annotated[
    str,
    Field(
        title="Account ID",
        description="The Akasha Compute account the data belongs to, such as AK-1001.",
        pattern=ACCOUNT_ID_PATTERN,
    ),
]
InstanceId = Annotated[
    str,
    Field(
        title="Instance ID",
        description="The GPU instance, such as gpu-nil-01. It must belong to the account.",
        pattern=INSTANCE_ID_PATTERN,
    ),
]


class AccountRequest(GpuCloudModel):
    """A read of one account's data."""

    account_id: AccountId


class InstanceRequest(GpuCloudModel):
    """A read of one instance of an account."""

    account_id: AccountId
    instance_id: InstanceId
