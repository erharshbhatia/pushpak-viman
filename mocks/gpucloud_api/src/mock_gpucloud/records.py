"""What the API creates, and the idempotency keys it was created under."""

from collections.abc import Callable
from dataclasses import dataclass, field

from connectors_gpucloud.models import (
    FeedbackRequest,
    InstanceOperation,
    QuotaIncrease,
    Ticket,
)


@dataclass(slots=True)
class Records:
    operations: dict[str, InstanceOperation] = field(default_factory=dict)
    operation_accounts: dict[str, str] = field(default_factory=dict)
    tickets: dict[str, Ticket] = field(default_factory=dict)
    quota_requests: dict[str, QuotaIncrease] = field(default_factory=dict)
    quota_accounts: dict[str, str] = field(default_factory=dict)
    feedback: list[FeedbackRequest] = field(default_factory=list)
    _by_key: dict[tuple[str, str], str] = field(default_factory=dict)
    _numbers: dict[str, int] = field(default_factory=dict)

    def next_id(self, prefix: str) -> str:
        """`op-000001`, `op-000002`, …: the same order gives the same ids every run."""
        number = self._numbers.get(prefix, 0) + 1
        self._numbers[prefix] = number
        return f"{prefix}-{number:06d}"

    def once(self, kind: str, key: str, create: Callable[[], str]) -> str:
        """The id created under `key`; `create` runs only for a new key."""
        found = self._by_key.get((kind, key))
        if found is None:
            found = create()
            self._by_key[kind, key] = found
        return found

    def created_under(self, kind: str, key: str) -> str | None:
        return self._by_key.get((kind, key))
