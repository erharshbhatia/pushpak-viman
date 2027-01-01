from collections.abc import Sequence
from dataclasses import dataclass

from engine.application.builder.fixtures import (
    FixtureDraft,
    FixtureInfo,
    FixtureService,
    synthesize_fixture,
)
from engine.bootstrap import Container
from engine.domain.coverage import Constraint
from engine.domain.test_fixture import FixtureOrigin, TestFixture
from engine.domain.values import JsonValue


class FakeSynthesizer:
    def packaged(self) -> list[FixtureInfo]:
        return [FixtureInfo(id="packaged")]

    def synthesize(
        self, constraints: Sequence[dict[str, JsonValue]], base_hint: str | None
    ) -> FixtureDraft:
        assert base_hint == "packaged"
        assert constraints == [
            {
                "path": "ctx.example",
                "op": "==",
                "value": 42,
                "writer_node": None,
                "tool": None,
                "field": None,
            }
        ]
        return FixtureDraft(base=base_hint, data={"ctx.example": 42})


def test_fixture_service_delegates_to_the_configured_adapter(container: Container) -> None:
    service = FixtureService(container.uow_factory, "test", container.ids, FakeSynthesizer(), None)
    assert [fixture.id for fixture in service.packaged()] == ["packaged"]
    draft = service.synthesize((Constraint("ctx.example", "==", 42),), "packaged")
    assert isinstance(draft, FixtureDraft)
    row = service.generated(draft, actor="test")
    assert isinstance(row, TestFixture)
    assert row.origin is FixtureOrigin.GENERATED
    assert row.base == "packaged"
    assert row.data == {"ctx.example": 42}


def test_count_constraints_adapt_to_structural_connector_result() -> None:
    @dataclass
    class Synthesized:
        base: str | None
        data: dict[str, JsonValue]
        notes: list[str]

    class Adapter:
        def packaged(self) -> list[FixtureInfo]:
            return []

        def synthesize(
            self, constraints: Sequence[dict[str, JsonValue]], base_hint: str | None
        ) -> Synthesized:
            assert [(c["field"], c["op"], c["value"]) for c in constraints] == [
                ("count", "count==", 2),
                ("count", "!=", 0),
                ("count", ">=", 2),
            ]
            return Synthesized(base_hint, {"collection": ["first", "second"]}, [])

    constraints = tuple(
        Constraint("ctx.items", operator, value, tool="test.read", field="")
        for operator, value in (("size==", 2), ("size!=", 0), ("size>=", 2))
    )
    assert synthesize_fixture(Adapter(), constraints, "packaged") == FixtureDraft(
        base="packaged", data={"collection": ["first", "second"]}, covers=("test.read",)
    )
