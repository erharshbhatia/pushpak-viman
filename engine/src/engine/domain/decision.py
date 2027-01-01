"""Policy evaluations (`decision`): every `DECIDE` records what it read and chose."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from engine.domain.values import JsonValue


@dataclass(frozen=True, slots=True, kw_only=True)
class Decision:
    decision_id: UUID
    tenant_id: str
    traversal_id: UUID
    visit_seq: int
    node_id: str
    graph_id: str
    graph_version: int
    policy_id: str
    matched_rule: str | None
    """None when the policy's `on_unknown` result was used."""
    is_unknown: bool
    inputs: Mapping[str, JsonValue]
    outcome: Mapping[str, JsonValue]
    decided_at: datetime
    reason_codes: tuple[str, ...] = field(default_factory=tuple)
