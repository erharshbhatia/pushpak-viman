import json
from pathlib import Path

import httpx
import pytest

from engine.bootstrap import build_builder_services, build_check_runner
from engine.domain.graph_check import CheckRunStatus
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.linter.context import ValidationEnv
from simulator.checker import SimulatorScenarioChecker
from simulator.explore import local_check
from simulator.loader import parse_scenarios
from simulator.spec.scenario import TestSuite
from tests.builder.api.conftest import (
    BASE,
    CLIENT_HEADERS,
    PREFIX,
    BuilderApi,
    router_app,
)
from tests.reserve.extension import install


async def test_accept_and_dismiss_suggestions_without_replacing_the_draft(api: BuilderApi) -> None:
    draft = await api.draft()
    assert draft.is_success
    url = f"{PREFIX}/drafts/toy_survey"
    generated = await api.client.post(f"{url}/suggestions:generate", json={"max_paths": 20})
    assert generated.status_code == 200, generated.text
    suggestions = generated.json()
    assert len(suggestions) >= 2
    assert (await api.client.get(url)).json()["scenarios"] == draft.json()["scenarios"]
    assert (await api.client.get(url)).headers["ETag"] == '"1"'
    accepted = next(row for row in suggestions if row["status"] == "NEW")
    assert isinstance(parse_scenarios([accepted["scenario"]], file="generated"), TestSuite)
    accept_url = f"{PREFIX}/suggestions/{accepted['id']}:accept"
    assert (await api.client.post(accept_url, json={})).status_code == 428
    stale = await api.client.post(accept_url, json={}, headers={"If-Match": '"9"'})
    assert stale.status_code == 409, stale.text
    saved = await api.client.post(accept_url, json={}, headers={"If-Match": '"1"'})
    assert saved.status_code == 200, saved.text
    assert saved.headers["ETag"] == '"2"'
    assert saved.json()["scenarios"] == [*draft.json()["scenarios"], accepted["scenario"]]
    dismissed = next(row for row in suggestions if row["id"] != accepted["id"])
    response = await api.client.post(f"{PREFIX}/suggestions/{dismissed['id']}:dismiss", json={})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "DISMISSED"
    listed = {
        row["id"]: row["status"] for row in (await api.client.get(f"{url}/suggestions")).json()
    }
    assert listed[accepted["id"]] == "ACCEPTED"
    assert listed[dismissed["id"]] == "DISMISSED"


async def test_suggestion_generation_rejects_bad_parameters_and_missing_drafts(
    api: BuilderApi,
) -> None:
    url = f"{PREFIX}/drafts/absent/suggestions"
    assert (await api.client.get(url)).status_code == 404
    assert (await api.client.post(f"{url}:generate", json={})).status_code == 404
    assert (await api.client.post(f"{url}:generate", json={"max_paths": 0})).status_code == 422


@pytest.mark.parametrize("invalid_node", ["assign", "read"])
async def test_generate_suggestions_with_uncompiled_draft_expressions(
    api: BuilderApi, env: ValidationEnv, tmp_path: Path, invalid_node: str
) -> None:
    drafted = await api.draft()
    assert drafted.is_success, drafted.text
    spec = drafted.json()["spec"]
    spec["context"] = {
        "subject": {"type": "string", "source": "COMPUTED"},
        "counter": {"type": "engine.Counter", "source": "COMPUTED"},
    }
    spec["entry"] = "seed_subject"
    spec["nodes"] = {
        "seed_subject": {
            "type": "SET",
            "set": {"ctx.subject": "'initial'"},
            "edges": {"next": "read"},
        },
        "read": {
            "type": "FETCH",
            "calls": {
                "current": {
                    "tool": "engine.counter.get",
                    "input": {
                        "namespace": "'example'",
                        "subject": "invalid(" if invalid_node == "read" else "ctx.subject",
                    },
                    "save_as": "ctx.counter",
                }
            },
            "edges": {"next": "route", "error": "other"},
        },
        "route": {
            "type": "BRANCH",
            "edges": {
                "next": [
                    {"when": "ctx.counter.count == 0", "to": "assign"},
                    {"when": "ctx.counter.count != 0", "to": "done"},
                    {"to": "other"},
                ]
            },
        },
        "assign": {
            "type": "SET",
            "set": {"ctx.subject": "invalid(" if invalid_node == "assign" else "'changed'"},
            "edges": {"next": "read"},
        },
        "done": {"type": "COMPLETE", "outcome": "COMPLETED"},
        "other": {"type": "COMPLETE", "outcome": "OTHER"},
    }
    spec["defaults"] = {}
    saved = await api.save("toy_survey", 1, spec=spec, scenarios=[])
    assert saved.is_success, saved.text
    generated = await api.client.post(
        f"{PREFIX}/drafts/toy_survey/suggestions:generate",
        json={"criterion": "SIMPLE_PATHS"},
    )
    assert generated.status_code == 200, generated.text
    row = next(
        row
        for row in generated.json()
        if "assign->read:next" in row["scenario"]["generated"]["edges"]
        and "route->done:next" in row["scenario"]["generated"]["edges"]
    )
    assert row["status"] == "NEW"
    assert row["diagnosis"] is None
    isolated = tmp_path / "malformed"
    isolated.mkdir()
    graph = isolated / "graph.yaml"
    graph.write_text(json.dumps(spec), encoding="utf-8")
    world = load_coverage_world(graph, env, graphs_dir=isolated)
    checked = await local_check(world, [row["scenario"]], follow_path=True)
    assert checked.status is CheckRunStatus.ERROR
    assert checked.error is not None
    assert "did not compile" in checked.error


async def test_accepted_suggestion_with_console_metadata_passes_gate(api: BuilderApi) -> None:
    assert (await api.draft()).is_success
    assert (await api.save("toy_survey", 1, scenarios=[])).is_success
    checker = SimulatorScenarioChecker(models=api.container.settings.models)
    services = build_builder_services(
        api.container, api.registry, api.loader, checker=checker, extension_hooks=[install]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        url = f"{PREFIX}/drafts/toy_survey"
        generated = await client.post(f"{url}/suggestions:generate", json={})
        assert generated.is_success, generated.text
        row = next(row for row in generated.json() if row["status"] == "NEW")
        accepted = await client.post(
            f"{PREFIX}/suggestions/{row['id']}:accept", json={}, headers={"If-Match": '"2"'}
        )
        assert accepted.is_success, accepted.text
        (scenario,) = accepted.json()["scenarios"]
        scenario["generated"].pop("edges")
        validated = await client.post(
            f"{PREFIX}/validate/scenarios", json={"scenarios": [scenario]}
        )
        assert validated.is_success, validated.text
        assert validated.json() == {"valid": True, "diagnostics": []}
        assert (await api.save("toy_survey", 3, scenarios=[scenario])).is_success
        queued = await client.post(f"{url}/checks", json={"kind": "GATE"})
        assert queued.status_code == 202, queued.text
        tick = await build_check_runner(api.container, checker, owner="accepted-test").run_once()
        assert tick.finished is not None
        assert tick.finished.report is not None
        assert tick.finished.report["status"] == "PASSED", tick.finished.report
