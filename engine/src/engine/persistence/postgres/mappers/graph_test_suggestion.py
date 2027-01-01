from typing import Any

from sqlalchemy import RowMapping

from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion


def suggestion_to_row(suggestion: TestSuggestion) -> dict[str, Any]:
    return {
        "id": suggestion.id,
        "tenant_id": suggestion.tenant_id,
        "graph_id": suggestion.graph_id,
        "draft_revision": suggestion.draft_revision,
        "spec_checksum": suggestion.spec_checksum,
        "path_id": suggestion.path_id,
        "criterion": suggestion.criterion.value,
        "scenario": dict(suggestion.scenario),
        "fixture_ref": suggestion.fixture_ref,
        "status": suggestion.status.value,
        "reason": suggestion.reason,
        "needs_model": suggestion.needs_model,
        "diagnosis": dict(suggestion.diagnosis) if suggestion.diagnosis is not None else None,
    }


def suggestion_from_row(row: RowMapping) -> TestSuggestion:
    return TestSuggestion(
        id=row["id"],
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        draft_revision=row["draft_revision"],
        spec_checksum=row["spec_checksum"],
        path_id=row["path_id"],
        criterion=CoverageCriterion(row["criterion"]),
        scenario=row["scenario"],
        fixture_ref=row["fixture_ref"],
        status=SuggestionStatus(row["status"]),
        reason=row["reason"],
        needs_model=row["needs_model"],
        diagnosis=row["diagnosis"],
    )
