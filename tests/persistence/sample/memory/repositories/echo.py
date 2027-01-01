"""Sample memory repository (test-only): the twin of PostgresEchoRepository."""

from engine.persistence.memory.store import Collection
from engine.persistence.memory.uow import MemoryUnitOfWork, TransactionSource
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from tests.persistence.sample.ports.echo import EchoRecord, EchoRepository

ECHOES: Collection[str, EchoRecord] = Collection("p0_sample.echo")


class MemoryEchoRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def put(self, record: EchoRecord) -> InsertResult[EchoRecord]:
        rows = self._transaction().rows(ECHOES)
        existing = rows.get(record.key)
        if existing is not None:
            return Existing(existing)
        rows[record.key] = record
        return Created(record)

    async def get(self, key: str) -> EchoRecord | None:
        return self._transaction().rows(ECHOES).get(key)

    async def list_page(self, *, limit: int, after: Cursor | None = None) -> Page[EchoRecord]:
        rows = self._transaction().rows(ECHOES)
        keys = sorted(k for k in rows if after is None or k > after.token)
        records = tuple(rows[k] for k in keys[:limit])
        next_cursor = Cursor(records[-1].key) if len(keys) > limit else None
        return Page(items=records, next_cursor=next_cursor)


class MemoryEchoUnitOfWork(MemoryUnitOfWork):
    @property
    def echoes(self) -> EchoRepository:
        return self._repository(MemoryEchoRepository)
