"""The visit log (`node_visit`): one append-only row per visit."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.values import JsonValue


class VisitStatus(StrEnum):
    COMPLETED = "COMPLETED"
    """The node finished and the walker followed `edge_label` (or entered a frame)."""
    YIELDED = "YIELDED"
    """The node asked the customer and the traversal paused."""
    WAITING = "WAITING"
    """The node opened a wait (event, timer, human) and the traversal paused."""
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeVisit:
    traversal_id: UUID
    visit_seq: int
    tenant_id: str
    frame_depth: int
    graph_id: str
    graph_version: int
    node_id: str
    node_type: str
    status: VisitStatus
    edge_label: str | None
    to_node_id: str | None
    result: Mapping[str, JsonValue]
    """Writes, outcome, messages; model outputs later (replay never re-asks the model)."""
    started_at: datetime
    ended_at: datetime
