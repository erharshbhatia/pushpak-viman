from sqlalchemy import RowMapping

from engine.domain.test_fixture import FixtureOrigin, TestFixture


def fixture_from_row(row: RowMapping) -> TestFixture:
    return TestFixture(
        id=row["id"],
        tenant_id=row["tenant_id"],
        base=row["base"],
        data=row["data"],
        covers=tuple(row["covers"]),
        origin=FixtureOrigin(row["origin"]),
        created_by=row["created_by"],
        revision=row["revision"],
    )
