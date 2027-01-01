from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.graph_test_suggestion import (
    suggestion_from_row,
    suggestion_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph_test_suggestion as table

_ROUTE_COLUMNS = ("tenant_id", "graph_id", "spec_checksum", "criterion", "path_id")


class PostgresGraphTestSuggestionRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get(self, tenant_id: str, suggestion_id: UUID) -> TestSuggestion | None:
        result = await self._connection().execute(
            select(table).where(table.c.tenant_id == tenant_id, table.c.id == suggestion_id)
        )
        row = result.first()
        return suggestion_from_row(row._mapping) if row is not None else None

    async def create(
        self, suggestion: TestSuggestion, *, replace_id: UUID | None = None
    ) -> InsertResult[TestSuggestion]:
        row = suggestion_to_row(suggestion)
        statement = insert(table).values(**row)
        if replace_id is None:
            statement = statement.on_conflict_do_nothing()
        else:
            statement = statement.on_conflict_do_update(
                constraint="uq_graph_test_suggestion_route",
                set_={name: value for name, value in row.items() if name not in _ROUTE_COLUMNS},
                where=(table.c.id == replace_id)
                & table.c.status.in_((SuggestionStatus.NEW, SuggestionStatus.UNDRIVABLE)),
            )
        result = await self._connection().execute(statement.returning(table.c.id))
        if result.first() is not None:
            return Created(suggestion)
        result = await self._connection().execute(
            select(table).where(*(table.c[name] == row[name] for name in _ROUTE_COLUMNS))
        )
        stored = result.first()
        if stored is None:
            raise ConcurrencyConflict("the test suggestion was not stored")
        return Existing(suggestion_from_row(stored._mapping))

    async def list_for(
        self, tenant_id: str, graph_id: str, spec_checksum: str, *, limit: int
    ) -> tuple[TestSuggestion, ...]:
        result = await self._connection().execute(
            select(table)
            .where(
                table.c.tenant_id == tenant_id,
                table.c.graph_id == graph_id,
                table.c.spec_checksum == spec_checksum,
            )
            .order_by(table.c.id.desc())
            .limit(limit)
        )
        return tuple(suggestion_from_row(row._mapping) for row in result)

    async def mark(
        self,
        tenant_id: str,
        suggestion_id: UUID,
        *,
        expected: SuggestionStatus,
        status: SuggestionStatus,
    ) -> TestSuggestion | None:
        result = await self._connection().execute(
            update(table)
            .where(
                table.c.tenant_id == tenant_id,
                table.c.id == suggestion_id,
                table.c.status == expected.value,
            )
            .values(status=status.value)
            .returning(table)
        )
        row = result.first()
        return suggestion_from_row(row._mapping) if row is not None else None
