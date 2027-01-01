"""The fixtures API with a tenant's real adapter behind it: `tests/reserve`'s synthesizer,
loaded through bootstrap."""

from copy import deepcopy

import pytest

from engine.application.builder.fixtures import FixtureValidator
from engine.bootstrap import load_fixture_synthesizer
from tests.builder.api.conftest import PREFIX, BuilderApi, assert_problem
from tests.reserve.fixtures import BUNDLED, ReserveSynthesizer, create

BASE = "one_account_one_due"


async def test_save_validation_through_bootstrap(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = api.container.settings
    configured = settings.model_copy(
        update={
            "builder": settings.builder.model_copy(
                update={"fixture_synthesizer": "tests.reserve.fixtures:create"}
            )
        }
    )
    adapter = load_fixture_synthesizer(configured)
    assert isinstance(adapter, ReserveSynthesizer)
    assert isinstance(adapter, FixtureValidator)
    monkeypatch.setattr(api.services.fixtures, "_synthesizer", adapter)
    accounts = deepcopy(BUNDLED[BASE]["accounts"])
    accounts[0]["phone"] = "bad"
    invalid = {"base": BASE, "data": {"accounts": accounts}}
    collection = f"{PREFIX}/fixtures"
    response = await api.client.post(collection, json={"id": "adapter-test", **invalid})
    body = assert_problem(response, 422, "INVALID")
    assert body["diagnostics"][0]["yaml_path"] == "accounts[0].phone"
    assert body["diagnostics"][0]["message"] == "Use exactly 10 digits for this phone."
    assert body["diagnostics"][0]["fixture"] == 1
    target = f"{collection}/adapter-test"
    assert (await api.client.get(target)).status_code == 404
    assert (await api.client.get(collection)).json() == {"items": [], "next_cursor": None}
    valid = {"base": BASE, "data": {"summary": "Valid customer"}}
    created = await api.client.post(collection, json={"id": "adapter-test", **valid})
    assert created.status_code == 201, created.text
    assert (await api.client.get(collection)).json() == {
        "items": [created.json()],
        "next_cursor": None,
    }
    updated = await api.client.put(target, json=invalid, headers={"If-Match": '"1"'})
    assert_problem(updated, 422, "INVALID")
    assert (await api.client.get(target)).json() == created.json()


async def test_stored_base_validation_and_paged_listing(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api.services.fixtures, "_synthesizer", create(api.container.settings))
    collection = f"{PREFIX}/fixtures"
    parent = await api.client.post(
        collection,
        json={"id": "parent", "base": BASE, "data": {"summary": "Parent customer"}},
    )
    assert parent.status_code == 201, parent.text
    child = await api.client.post(
        collection,
        json={"id": "child", "base": "parent", "data": {"summary": "Child customer"}},
    )
    assert child.status_code == 201, child.text
    invalid = await api.client.post(
        collection, json={"id": "invalid", "base": "parent", "data": {"accounts": 5}}
    )
    assert assert_problem(invalid, 422, "INVALID")["diagnostics"][0]["field"] == "accounts"
    unknown = await api.client.post(
        collection, json={"id": "unknown", "base": "missing-parent", "data": {}}
    )
    assert "unknown fixture base" in assert_problem(unknown, 422, "INVALID")["detail"]
    first = await api.client.get(collection, params={"limit": 1})
    assert first.status_code == 200
    assert first.json()["items"] == [child.json()]
    assert first.json()["next_cursor"]
    second = await api.client.get(
        collection, params={"limit": 1, "cursor": first.json()["next_cursor"]}
    )
    assert second.status_code == 200
    assert second.json() == {"items": [parent.json()], "next_cursor": None}
