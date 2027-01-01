from collections.abc import Mapping
from dataclasses import dataclass

import httpx
import pytest

from engine.application.builder.fixtures import FixtureInfo, FixtureProblem
from engine.application.builder.ports import CheckCandidate, CheckReport, InlineFixture
from engine.bootstrap import build_builder_services
from engine.domain.values import JsonValue
from simulator.preview import SimulatorPreviewWorlds
from tests.builder.api.conftest import (
    BASE,
    CLIENT_HEADERS,
    PREFIX,
    SCENARIOS,
    BuilderApi,
    assert_problem,
    router_app,
)


class PackagedFixtures:
    def packaged(self) -> tuple[FixtureInfo, ...]:
        return (FixtureInfo(id="packaged"),)


@dataclass(frozen=True)
class Problem:
    field: str
    message: str
    value: JsonValue | None = None
    fixture: int | None = None


class ValidatedFixtures(PackagedFixtures):
    def validate(
        self, base: str | None, data: Mapping[str, JsonValue]
    ) -> list[FixtureProblem | Problem]:
        return [
            FixtureProblem(field, "must be a list", data[field])
            if field == "people"
            else Problem(field, "must be a list", data[field], fixture=1)
            for field in ("people", "items")
            if field in data and not isinstance(data[field], list)
        ]


async def test_fixture_base_can_come_from_preview_without_a_synthesizer(api: BuilderApi) -> None:
    services = build_builder_services(
        api.container,
        api.registry,
        api.loader,
        checker=None,
        preview_worlds=SimulatorPreviewWorlds(models=api.container.settings.models),
    )
    assert not services.fixtures.can_synthesize
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        options = await client.get(f"{PREFIX}/previews/options")
        assert options.status_code == 200, options.text
        base = options.json()["fixtures"][0]["id"]
        collection = f"{PREFIX}/fixtures"
        created = await client.post(collection, json={"id": "variant", "data": {}})
        assert created.status_code == 201, created.text
        variant = {"base": base, "data": {}}
        response = await client.post(collection, json={"id": "new-variant", **variant})
        assert response.status_code == 201, response.text
        response = await client.put(
            f"{collection}/variant", json=variant, headers={"If-Match": created.headers["ETag"]}
        )
        assert response.status_code == 200, response.text
        assert response.json()["base"] == base
        response = await client.post(
            collection, json={"id": "unknown-base", "base": "not-offered", "data": {}}
        )
        assert "not-offered" in assert_problem(response, 422, "INVALID")["detail"]
        response = await client.post(collection, json={"id": base, "data": {}})
        body = assert_problem(response, 422, "INVALID")
        assert body["diagnostics"][0]["field"] == "id"
        assert body["diagnostics"][0]["value"] == base


async def test_creating_a_stored_fixture_cannot_shadow_a_packaged_base(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api.services.fixtures, "_synthesizer", PackagedFixtures())
    collection = f"{PREFIX}/fixtures"
    variant = await api.client.post(
        collection, json={"id": "variant", "base": "packaged", "data": {"child": True}}
    )
    assert variant.status_code == 201, variant.text
    shadow = await api.client.post(
        collection, json={"id": "packaged", "data": {"unexpected": True}}
    )
    body = assert_problem(shadow, 422, "INVALID")
    assert body["diagnostics"] == [
        {
            "code": "FIXTURE_ID",
            "severity": "error",
            "yaml_path": "body.id",
            "field": "id",
            "message": "Choose a different ID. This ID belongs to a packaged fixture.",
            "value": "packaged",
        }
    ]
    assert (await api.client.get(f"{collection}/packaged")).status_code == 404
    assert (await api.draft()).is_success
    scenarios = [{**scenario, "fixture": {"ref": "variant"}} for scenario in SCENARIOS]
    assert (await api.save("toy_survey", 1, scenarios=scenarios)).is_success

    async def inspect_fixture(candidate: CheckCandidate) -> CheckReport:
        assert candidate.fixtures == {
            "variant": InlineFixture(base="packaged", data={"child": True})
        }
        return CheckReport.of([])

    api.checker.behaviour = inspect_fixture
    await api.passed_check("toy_survey")


async def test_fixture_identifier_format_diagnostics_on_create_and_update(api: BuilderApi) -> None:
    collection = f"{PREFIX}/fixtures"
    created = await api.client.post(collection, json={"id": "sample", "data": {}})
    assert created.status_code == 201, created.text
    bad_id = await api.client.post(collection, json={"id": "invalid id", "data": {}})
    bad_base = await api.client.put(
        f"{collection}/sample",
        json={"base": "invalid base", "data": {}},
        headers={"If-Match": created.headers["ETag"]},
    )
    for response, field in ((bad_id, "id"), (bad_base, "base")):
        assert assert_problem(response, 422, "INVALID")["diagnostics"] == [
            {
                "code": "FIXTURE_ID_FORMAT",
                "severity": "error",
                "yaml_path": f"body.{field}",
                "message": (
                    "Start with a letter or number. Use only letters, numbers, underscores, "
                    "hyphens and periods, up to 128 characters."
                ),
            }
        ]


async def test_fixture_crud_uses_revision_and_no_model_returns_503(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api.services.fixtures, "_synthesizer", PackagedFixtures())
    collection = f"{PREFIX}/fixtures"
    target = f"{collection}/sample"
    data = {"base": "packaged", "data": {"example": {"value": 2}}, "covers": ["test.read"]}
    created = await api.client.post(collection, json={"id": "sample", **data})
    assert created.status_code == 201, created.text
    assert created.headers["ETag"] == '"1"'
    assert created.json()["origin"] == "HAND"
    assert (await api.client.get(target)).json()["data"] == data["data"]
    assert (await api.client.get(collection)).json() == {
        "items": [created.json()],
        "next_cursor": None,
    }
    assert (await api.client.put(target, json=data)).status_code == 428
    token = {"If-Match": '"1"'}
    updated = await api.client.put(target, json={**data, "data": {"edited": True}}, headers=token)
    assert updated.status_code == 200, updated.text
    assert updated.headers["ETag"] == '"2"'
    assert (await api.client.request("DELETE", target, json={}, headers=token)).status_code == 409
    deleted = await api.client.request("DELETE", target, json={}, headers={"If-Match": '"2"'})
    assert deleted.status_code == 204, deleted.text
    assert (await api.client.get(target)).status_code == 404
    described = await api.client.post(f"{collection}:describe", json={"description": "Synthetic"})
    assert described.status_code == 503, described.text
    assert described.json()["code"] == "model_not_configured"


async def test_fixture_list_returns_a_cursor_until_the_last_page(api: BuilderApi) -> None:
    collection = f"{PREFIX}/fixtures"
    for fixture_id in ("z", "b", "B"):
        created = await api.client.post(collection, json={"id": fixture_id, "data": {}})
        assert created.status_code == 201, created.text
    first = await api.client.get(collection, params={"limit": 2})
    assert first.status_code == 200, first.text
    assert [row["id"] for row in first.json()["items"]] == ["B", "b"]
    assert first.json()["next_cursor"]
    final = await api.client.get(
        collection, params={"limit": 2, "cursor": first.json()["next_cursor"]}
    )
    assert final.status_code == 200, final.text
    assert [row["id"] for row in final.json()["items"]] == ["z"]
    assert final.json()["next_cursor"] is None
    assert (await api.client.get(collection, params={"limit": 101})).status_code == 422


async def test_fixture_create_and_update_validate_data_and_base(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api.services.fixtures, "_synthesizer", ValidatedFixtures())
    collection = f"{PREFIX}/fixtures"
    invalid = {"data": {"people": None, "items": 4}}
    response = await api.client.post(collection, json={"id": "sample", **invalid})
    body = assert_problem(response, 422, "INVALID")
    assert {problem["yaml_path"] for problem in body["diagnostics"]} == {"people", "items"}
    assert body["diagnostics"] == [
        {
            "code": "FIXTURE_DATA",
            "severity": "error",
            "yaml_path": "people",
            "field": "people",
            "message": "must be a list",
            "value": None,
        },
        {
            "code": "FIXTURE_DATA",
            "severity": "error",
            "yaml_path": "items",
            "field": "items",
            "message": "must be a list",
            "value": 4,
            "fixture": 1,
        },
    ]
    assert (await api.client.get(f"{collection}/sample")).status_code == 404

    unknown = {"base": "not-a-base", "data": {}}
    diagnostic = {
        "code": "FIXTURE_BASE",
        "severity": "error",
        "yaml_path": "body.base",
        "message": "Base fixture 'not-a-base' was not found. Choose an existing fixture.",
    }
    response = await api.client.post(collection, json={"id": "sample", **unknown})
    body = assert_problem(response, 422, "INVALID")
    assert "not-a-base" in body["detail"]
    assert body["diagnostics"] == [diagnostic]

    base = await api.client.post(collection, json={"id": "stored-base", "data": {}})
    assert base.status_code == 201, base.text
    target = f"{collection}/sample"
    sample = {"id": "sample", "base": "stored-base", "data": {"people": []}}
    created = await api.client.post(collection, json=sample)
    assert created.status_code == 201, created.text

    headers = {"If-Match": created.headers["ETag"]}
    response = await api.client.put(target, json=invalid, headers=headers)
    body = assert_problem(response, 422, "INVALID")
    assert {problem["yaml_path"] for problem in body["diagnostics"]} == {"people", "items"}
    assert [(p["field"], p["value"], p.get("fixture")) for p in body["diagnostics"]] == [
        ("people", None, None),
        ("items", 4, 1),
    ]
    response = await api.client.put(target, json=unknown, headers=headers)
    body = assert_problem(response, 422, "INVALID")
    assert "not-a-base" in body["detail"]
    assert body["diagnostics"] == [diagnostic]
    assert (await api.client.get(target)).json() == created.json()


@pytest.mark.parametrize("change", ["edit", "delete"])
async def test_fixture_change_invalidates_a_passing_gate(api: BuilderApi, change: str) -> None:
    collection = f"{PREFIX}/fixtures"
    target = f"{collection}/sample"
    assert (
        await api.client.post(collection, json={"id": "sample", "data": {"before": 1}})
    ).status_code == 201
    assert (await api.draft()).is_success
    scenarios = [{**scenario, "fixture": {"ref": "sample"}} for scenario in SCENARIOS]
    assert (await api.save("toy_survey", 1, scenarios=scenarios)).is_success
    await api.passed_check("toy_survey")
    token = {"If-Match": '"1"'}
    if change == "edit":
        response = await api.client.put(target, json={"data": {"after": 2}}, headers=token)
    else:
        response = await api.client.request("DELETE", target, json={}, headers=token)
    assert response.is_success, response.text
    blocked = await api.client.post(f"{PREFIX}/drafts/toy_survey/publish", json={"revision": 2})
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["code"] == "CHECK_MISSING"


async def test_stored_fixture_base_is_resolved_without_a_validator(api: BuilderApi) -> None:
    collection = f"{PREFIX}/fixtures"
    assert not api.services.fixtures.can_synthesize
    parent = {"settings": {"keep": 1, "overridden": 1}, "items": [1, 2]}
    child = {"settings": {"overridden": 2}, "items": [3]}
    created = await api.client.post(collection, json={"id": "parent", "data": parent})
    assert created.status_code == 201, created.text
    variant = await api.client.post(
        collection, json={"id": "child", "base": "parent", "data": child}
    )
    assert variant.status_code == 201, variant.text
    refused = await api.client.put(
        f"{collection}/parent",
        json={"base": "child", "data": parent},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert "cyclic fixture base" in assert_problem(refused, 422, "INVALID")["detail"]
    assert (await api.draft()).is_success
    scenarios = [{**scenario, "fixture": {"ref": "child"}} for scenario in SCENARIOS]
    assert (await api.save("toy_survey", 1, scenarios=scenarios)).is_success

    async def inspect_fixture(candidate: CheckCandidate) -> CheckReport:
        assert candidate.fixtures == {
            "child": InlineFixture(
                base=None,
                data={"settings": {"keep": 1, "overridden": 2}, "items": [3]},
            )
        }
        return CheckReport.of([])

    api.checker.behaviour = inspect_fixture
    await api.passed_check("toy_survey")
    deleted = await api.client.delete(
        f"{collection}/parent", headers={"If-Match": created.headers["ETag"]}
    )
    assert deleted.status_code == 204, deleted.text
    for refused in (
        await api.client.post(collection, json={"id": "new", "base": "child", "data": {}}),
        await api.client.put(
            f"{collection}/child",
            json={"base": "parent", "data": child},
            headers={"If-Match": variant.headers["ETag"]},
        ),
    ):
        assert "unknown fixture base 'parent'" in assert_problem(refused, 422, "INVALID")["detail"]
