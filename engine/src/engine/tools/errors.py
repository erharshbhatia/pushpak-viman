"""Tool failure taxonomy and the value connectors return for a failed call.

Failures are values, never exceptions, across the gateway (errors as
values at integration edges). `business_reason` is a stable code a graph can route on
(`business_error.NOT_FOUND`, `business_error.ALREADY_PAID`); `message` is for logs only.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class ToolErrorCategory(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    AUTH = "AUTH"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    TRANSIENT = "TRANSIENT"
    BUSINESS_REJECTION = "BUSINESS_REJECTION"
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    """The call may or may not have taken effect (timeout, connection drop after sending)."""
    NOT_READY = "NOT_READY"
    """The operation is not ready in this environment (readiness gate)."""

    @property
    def retryable(self) -> bool:
        return self in _RETRYABLE

    @property
    def is_business(self) -> bool:
        """A downstream answer the graph routes on (`business_error.<reason>`), not a fault."""
        return self in _BUSINESS


_RETRYABLE = frozenset({ToolErrorCategory.TRANSIENT, ToolErrorCategory.RATE_LIMITED})
_BUSINESS = frozenset(
    {
        ToolErrorCategory.NOT_FOUND,
        ToolErrorCategory.CONFLICT,
        ToolErrorCategory.BUSINESS_REJECTION,
    }
)


@dataclass(frozen=True, slots=True)
class ToolError:
    """A failed call as reported by a pipeline stage or connector.

    `retry_after_s` carries a provider's `Retry-After`; `evidence` the raw failure body.
    `sent` is False when the request certainly never reached the provider (safe to retry a
    write); True or None means it may have.
    """

    category: ToolErrorCategory
    business_reason: str | None = None
    message: str = ""
    retry_after_s: float | None = None
    evidence: object = None
    status_code: int | None = None
    sent: bool | None = None
    reply_message: str | None = field(default=None, repr=False)
    """Text explicitly exposed to a graph for a customer reply."""

    @property
    def retryable(self) -> bool:
        return self.category.retryable


def http_status_category(status: int) -> ToolErrorCategory | None:
    """HTTP status → category; None for 2xx (the body decides, X-2)."""
    if 200 <= status < 300:
        return None
    if status in (401, 403):
        return ToolErrorCategory.AUTH
    if status == 404:
        return ToolErrorCategory.NOT_FOUND
    if status == 409:
        return ToolErrorCategory.CONFLICT
    if status == 429:
        return ToolErrorCategory.RATE_LIMITED
    if status in (400, 422):
        return ToolErrorCategory.INVALID_INPUT
    if status >= 500:
        return ToolErrorCategory.TRANSIENT
    return ToolErrorCategory.BUSINESS_REJECTION
