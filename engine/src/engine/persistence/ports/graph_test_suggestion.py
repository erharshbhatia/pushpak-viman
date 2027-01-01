from typing import Protocol
from uuid import UUID

from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.persistence.ports.results import InsertResult


class GraphTestSuggestionRepository(Protocol):
    async def get(self, tenant_id: str, suggestion_id: UUID) -> TestSuggestion | None: ...

    async def create(
        self, suggestion: TestSuggestion, *, replace_id: UUID | None = None
    ) -> InsertResult[TestSuggestion]:
        """Store by route identity, or return its existing row. A matching, undecided
        `replace_id` may be replaced with the regenerated suggestion."""
        ...

    async def list_for(
        self, tenant_id: str, graph_id: str, spec_checksum: str, *, limit: int
    ) -> tuple[TestSuggestion, ...]: ...

    async def mark(
        self,
        tenant_id: str,
        suggestion_id: UUID,
        *,
        expected: SuggestionStatus,
        status: SuggestionStatus,
    ) -> TestSuggestion | None: ...
