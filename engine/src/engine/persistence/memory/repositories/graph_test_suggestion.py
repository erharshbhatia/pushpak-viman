from dataclasses import replace
from uuid import UUID

from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Existing, InsertResult

type Key = tuple[str, UUID]
SUGGESTIONS: Collection[Key, TestSuggestion] = Collection("engine.graph_test_suggestion")
type RouteKey = tuple[str, str, str, CoverageCriterion, str]
ROUTES: Collection[RouteKey, UUID] = Collection("engine.graph_test_suggestion.route")


class MemoryGraphTestSuggestionRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get(self, tenant_id: str, suggestion_id: UUID) -> TestSuggestion | None:
        return self._transaction().latest_rows(SUGGESTIONS).get((tenant_id, suggestion_id))

    async def create(
        self, suggestion: TestSuggestion, *, replace_id: UUID | None = None
    ) -> InsertResult[TestSuggestion]:
        transaction = self._transaction()
        route = (
            suggestion.tenant_id,
            suggestion.graph_id,
            suggestion.spec_checksum,
            suggestion.criterion,
            suggestion.path_id,
        )
        lock_or_conflict(transaction, ROUTES, route)
        routes = transaction.rows(ROUTES)
        prior_id = routes.get(route)
        key = (suggestion.tenant_id, suggestion.id)
        lock_or_conflict(transaction, SUGGESTIONS, key)
        rows = transaction.rows(SUGGESTIONS)
        if key in rows:
            return Existing(rows[key])
        if prior_id is not None:
            prior_key = (suggestion.tenant_id, prior_id)
            lock_or_conflict(transaction, SUGGESTIONS, prior_key)
            prior = rows[prior_key]
            if prior_id != replace_id or prior.status not in (
                SuggestionStatus.NEW,
                SuggestionStatus.UNDRIVABLE,
            ):
                return Existing(prior)
            del rows[prior_key]
        rows[key] = suggestion
        routes[route] = suggestion.id
        return Created(suggestion)

    async def list_for(
        self, tenant_id: str, graph_id: str, spec_checksum: str, *, limit: int
    ) -> tuple[TestSuggestion, ...]:
        matches = (
            row
            for row in self._transaction().latest_rows(SUGGESTIONS).values()
            if (row.tenant_id, row.graph_id, row.spec_checksum)
            == (tenant_id, graph_id, spec_checksum)
        )
        return tuple(sorted(matches, key=lambda row: row.id, reverse=True)[:limit])

    async def mark(
        self,
        tenant_id: str,
        suggestion_id: UUID,
        *,
        expected: SuggestionStatus,
        status: SuggestionStatus,
    ) -> TestSuggestion | None:
        transaction = self._transaction()
        key = (tenant_id, suggestion_id)
        lock_or_conflict(transaction, SUGGESTIONS, key)
        rows = transaction.rows(SUGGESTIONS)
        existing = rows.get(key)
        if existing is None or existing.status is not expected:
            return None
        updated = replace(existing, status=status)
        rows[key] = updated
        return updated
