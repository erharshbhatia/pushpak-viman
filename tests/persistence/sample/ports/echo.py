"""Sample port: `EchoRepository` (test-only)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from engine.persistence.ports.results import Cursor, InsertResult, Page
from engine.persistence.ports.uow import UnitOfWork


@dataclass(frozen=True, slots=True)
class EchoRecord:
    key: str
    message: str
    created_at: datetime


class EchoRepository(Protocol):
    async def put(self, record: EchoRecord) -> InsertResult[EchoRecord]:
        """Insert if `key` is new (`Created`); otherwise return the stored row (`Existing`)."""
        ...

    async def get(self, key: str) -> EchoRecord | None: ...

    async def list_page(self, *, limit: int, after: Cursor | None = None) -> Page[EchoRecord]:
        """Rows ordered by key, at most `limit` per page (keyset pagination)."""
        ...


class EchoUnitOfWork(UnitOfWork, Protocol):
    @property
    def echoes(self) -> EchoRepository: ...
