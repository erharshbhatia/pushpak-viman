"""Generated test proposals, separate from the authored scenario suite."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from engine.domain.coverage import CoverageCriterion
from engine.domain.values import JsonValue


class SuggestionStatus(StrEnum):
    NEW = "NEW"
    ACCEPTED = "ACCEPTED"
    DISMISSED = "DISMISSED"
    UNDRIVABLE = "UNDRIVABLE"


@dataclass(frozen=True, slots=True, kw_only=True)
class TestSuggestion:
    __test__ = False

    id: UUID
    tenant_id: str
    graph_id: str
    draft_revision: int
    spec_checksum: str
    path_id: str
    criterion: CoverageCriterion
    scenario: Mapping[str, JsonValue]
    fixture_ref: str | None = None
    status: SuggestionStatus = SuggestionStatus.NEW
    reason: str | None = None
    needs_model: bool = False
    diagnosis: Mapping[str, JsonValue] | None = None
