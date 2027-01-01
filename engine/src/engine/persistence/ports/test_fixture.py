from typing import Protocol

from engine.domain.test_fixture import TestFixture
from engine.persistence.ports.results import Cursor, InsertResult, Page


class TestFixtureRepository(Protocol):
    async def lock_inheritance(self, tenant_id: str) -> None: ...

    async def get(self, tenant_id: str, fixture_id: str) -> TestFixture | None: ...

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestFixture]: ...

    async def create(self, fixture: TestFixture) -> InsertResult[TestFixture]: ...

    async def save(self, fixture: TestFixture, *, expected_revision: int) -> TestFixture: ...

    async def delete(self, tenant_id: str, fixture_id: str, *, expected_revision: int) -> None: ...
