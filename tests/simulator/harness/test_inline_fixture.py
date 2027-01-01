"""Stored and patched fixtures resolve to the data the mock loads."""

from engine.application.builder.ports import InlineFixture
from simulator.check_world import resolve_fixture
from simulator.spec.scenario import FixturePatch, FixtureRef

STORED = {"saved": InlineFixture(base="base", data={"old": 1})}


def test_a_reference_gives_the_stored_fixture() -> None:
    ref = resolve_fixture(FixtureRef(ref="saved"), STORED)

    assert isinstance(ref, InlineFixture)
    assert ref.to_json() == {"base": "base", "data": {"old": 1}}


def test_a_patch_gives_its_base_and_data() -> None:
    patch = resolve_fixture(FixturePatch(base="base", patch={"new": 2}), STORED)

    assert isinstance(patch, InlineFixture)
    assert patch.to_json() == {"base": "base", "data": {"new": 2}}
