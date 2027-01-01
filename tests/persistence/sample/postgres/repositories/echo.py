"""Sample Postgres repository + table (test-only; created by the harness, not by migrations)."""

from sqlalchemy import Column, DateTime, MetaData, Row, Table, Text, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.tables import NAMING_CONVENTION
from engine.persistence.postgres.uow import ConnectionSource, PostgresUnitOfWork
from tests.persistence.sample.ports.echo import EchoRecord, EchoRepository

SAMPLE_SCHEMA = "p0_sample"
sample_metadata = MetaData(schema=SAMPLE_SCHEMA, naming_convention=NAMING_CONVENTION)
echo_table = Table(
    "echo",
    sample_metadata,
    Column("key", Text, primary_key=True),
    Column("message", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class PostgresEchoRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def put(self, record: EchoRecord) -> InsertResult[EchoRecord]:
        statement = (
            insert(echo_table)
            .values(key=record.key, message=record.message, created_at=record.created_at)
            .on_conflict_do_nothing(index_elements=[echo_table.c.key])
            .returning(echo_table.c.key)
        )
        inserted = (await self._connection().execute(statement)).first()
        if inserted is not None:
            return Created(record)
        existing = await self.get(record.key)
        if existing is None:
            raise ConcurrencyConflict(f"echo {record.key!r} vanished during insert")
        return Existing(existing)

    async def get(self, key: str) -> EchoRecord | None:
        row = (
            await self._connection().execute(select(echo_table).where(echo_table.c.key == key))
        ).first()
        return _to_record(row) if row is not None else None

    async def list_page(self, *, limit: int, after: Cursor | None = None) -> Page[EchoRecord]:
        query = select(echo_table).order_by(echo_table.c.key).limit(limit + 1)
        if after is not None:
            query = query.where(echo_table.c.key > after.token)
        rows = (await self._connection().execute(query)).all()
        records = tuple(_to_record(row) for row in rows[:limit])
        next_cursor = Cursor(records[-1].key) if len(rows) > limit else None
        return Page(items=records, next_cursor=next_cursor)


def _to_record(row: Row[tuple[str, str, object]]) -> EchoRecord:
    return EchoRecord(key=row.key, message=row.message, created_at=row.created_at)


class PostgresEchoUnitOfWork(PostgresUnitOfWork):
    @property
    def echoes(self) -> EchoRepository:
        return self._repository(PostgresEchoRepository)


async def create_sample_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.exec_driver_sql(f"CREATE SCHEMA IF NOT EXISTS {SAMPLE_SCHEMA}")
        await connection.run_sync(sample_metadata.create_all)


async def drop_sample_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {SAMPLE_SCHEMA} CASCADE")
