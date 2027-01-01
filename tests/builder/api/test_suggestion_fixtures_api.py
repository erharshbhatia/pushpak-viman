from dataclasses import replace

import pytest

from engine.application.builder.fixtures import FixtureDraft, FixtureService, Unsatisfiable
from engine.application.builder.generation import (
    GeneratedScenario,
    GenerationWorld,
    ScenarioSynthesizer,
)
from engine.domain.coverage import Constraint, CoveragePath
from engine.domain.values import JsonValue
from tests.builder.api.conftest import PREFIX, BuilderApi


async def test_regeneration_replaces_deleted_fixture_reference(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    generate = ScenarioSynthesizer.from_path

    def with_fixture_constraint(
        self: ScenarioSynthesizer, path: CoveragePath, world: GenerationWorld
    ) -> GeneratedScenario:
        return replace(generate(self, path, world), constraints=(Constraint("ctx.value", "==", 1),))

    monkeypatch.setattr(ScenarioSynthesizer, "from_path", with_fixture_constraint)
    monkeypatch.setattr(FixtureService, "synthesize", lambda *_: FixtureDraft(data={"value": 1}))
    assert (await api.draft()).is_success
    url = f"{PREFIX}/drafts/toy_survey/suggestions:generate"
    original = await api.client.post(url, json={})
    assert original.is_success, original.text
    first = next(row for row in original.json() if row["status"] == "NEW")
    reference = first["scenario"]["fixture"]["ref"]
    deleted = await api.client.request(
        "DELETE", f"{PREFIX}/fixtures/{reference}", json={}, headers={"If-Match": '"1"'}
    )
    assert deleted.status_code == 204, deleted.text
    regenerated = await api.client.post(url, json={})
    assert regenerated.is_success, regenerated.text
    second = next(row for row in regenerated.json() if row["path_id"] == first["path_id"])
    replacement = second["scenario"]["fixture"]["ref"]
    assert second["id"] != first["id"]
    assert replacement != reference
    assert (await api.client.get(f"{PREFIX}/fixtures/{replacement}")).is_success


@pytest.mark.parametrize(
    "fixture", ["example", {"base": "example", "patch": {}}, {"ref": "example"}]
)
async def test_count_route_can_use_a_draft_fixture_without_an_adapter(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch, fixture: JsonValue
) -> None:
    generate = ScenarioSynthesizer.from_path

    def with_count(
        self: ScenarioSynthesizer, path: CoveragePath, world: GenerationWorld
    ) -> GeneratedScenario:
        return replace(
            generate(self, path, world),
            constraints=(Constraint("ctx.items", "size==", 2, tool="test.lookup"),),
        )

    monkeypatch.setattr(ScenarioSynthesizer, "from_path", with_count)
    if fixture == {"ref": "example"}:
        stored = await api.client.post(f"{PREFIX}/fixtures", json={"id": "example", "data": {}})
        assert stored.is_success, stored.text
    assert (await api.draft()).is_success
    scenario = {
        "id": "example",
        "title": "Example",
        "fixture": fixture,
        "script": [{"user": "hello"}],
    }
    assert (await api.save("toy_survey", 1, scenarios=[scenario])).is_success
    generated = await api.client.post(f"{PREFIX}/drafts/toy_survey/suggestions:generate", json={})
    assert generated.is_success, generated.text
    assert any(
        row["status"] == "NEW" and row["scenario"]["fixture"] == fixture for row in generated.json()
    )


async def test_fixture_refusal_uses_route_conditions_instead_of_adapter_symbols(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    generate = ScenarioSynthesizer.from_path

    def with_count(
        self: ScenarioSynthesizer, path: CoveragePath, world: GenerationWorld
    ) -> GeneratedScenario:
        first, *rest = path.steps
        condition = Constraint("ctx.items", "size==", 1, first.edge.source, "test.lookup")
        return replace(
            generate(
                self,
                replace(path, steps=(replace(first, constraints=(condition,)), *rest)),
                world,
            ),
            constraints=(condition,),
        )

    monkeypatch.setattr(ScenarioSynthesizer, "from_path", with_count)
    monkeypatch.setattr(
        FixtureService,
        "synthesize",
        lambda *_: Unsatisfiable(
            "The fixture generator cannot create these records", "test.lookup count count== 1"
        ),
    )
    assert (await api.draft()).is_success
    generated = await api.client.post(f"{PREFIX}/drafts/toy_survey/suggestions:generate", json={})
    assert generated.is_success, generated.text
    diagnosis = next(
        row["diagnosis"]
        for row in generated.json()
        if row["diagnosis"]
        and row["diagnosis"]["why"].startswith("The fixture generator cannot create these records")
    )
    assert diagnosis["headline"].startswith("No fixture satisfies the route requirement")
    assert "'Greet' finds exactly 1 record" in diagnosis["why"]
    assert "count count==" not in diagnosis["fixes"][0]["detail"]
