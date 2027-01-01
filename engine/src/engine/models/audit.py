"""Model-call audit hook.

Adapters build one `ModelCallRecord` per paid call (per agent run for `AgentRunner`) and hand
it to a `ModelCallRecorder`. Bootstrap wires the repository-backed recorder
(`audit_store.RepositoryModelCallRecorder`: own unit of work, so a failed checkpoint doesn't
lose the record); `NoOpModelCallRecorder` is for callers that want no audit.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import JsonValue

from engine.models.port import ModelCallScope, Usage
from engine.models.tiers import Tier


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelCallRecord:
    """What `model_call` stores. `request` is redacted by the adapter: no prompt text or images,
    only their shape (part kinds and sizes, schema name, prompt ref). `stop_reason` is the
    normalized finish reason or failure kind.
    """

    scope: ModelCallScope
    tier: Tier
    model_id: str
    usage: Usage
    latency_ms: int
    stop_reason: str
    request: Mapping[str, JsonValue]
    response: Mapping[str, JsonValue]


class ModelCallRecorder(Protocol):
    async def record(self, record: ModelCallRecord) -> None:
        """Persist one record. Must not raise for storage faults that would lose the model
        result; implementations log and continue (the model call already happened)."""
        ...


class NoOpModelCallRecorder:
    """Discards records (for callers that want no audit)."""

    async def record(self, record: ModelCallRecord) -> None:
        return None
