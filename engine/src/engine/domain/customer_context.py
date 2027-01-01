"""Fresh, opaque customer references for one conversation."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

CustomerRef = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*:.+$")]


class CustomerContextStatus(StrEnum):
    FOUND = "FOUND"
    NONE = "NONE"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class CustomerContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: CustomerContextStatus
    customer_refs: tuple[CustomerRef, ...] = ()
    fetched_at: datetime | None = None
    expires_at: datetime | None = None
    source_key: str | None = None
    """Opaque fingerprint of the channel identity used to fetch these references."""
