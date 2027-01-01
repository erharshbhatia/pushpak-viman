import re
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import replace
from typing import Any

import httpx
import pytest

from engine.application.builder.fixtures import Unsatisfiable
from engine.bootstrap import (
    Container,
    build_builder_services,
    build_check_runner,
    build_graph_loader,
    build_graph_validation_env,
    load_fixture_synthesizer,
)
from engine.domain.values import JsonValue
from engine.graph.registry import GraphRegistry
from engine.settings import ModelSettings
from simulator.checker import SimulatorScenarioChecker
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, router_app
from tests.builder.conftest import import_dir
from tests.conftest import DEMO_GRAPHS
from tests.reserve.extension import install
from tests.reserve.fixtures import ReserveSynthesizer, Synthesized

GRAPH = "/v1/builder/drafts/renew_reservation"
EDITOR = "/v1/builder"
VARIANTS = {
    "a83d0d12aa8a37fbda84": "EXPECTATION_MISMATCH",
    "1bea28ad0988176d9f94": "ROUTE_DIVERGED",
    "2d6c932c009d14cdf022": "ROUTE_STOPPED",
}
"""Generated paths of `renew_reservation`, each edited below to fail in one known way."""


def _select_suggestions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_path = {row["path_id"]: row for row in rows}
    runnable = [by_path[path_id] for path_id in VARIANTS]
    assert all(row["status"] == "NEW" and not row["needs_model"] for row in runnable)
    return [
        *runnable,
        next(row for row in rows if row["status"] == "UNDRIVABLE"),
        next(row for row in rows if row["status"] == "NEW" and row["needs_model"]),
    ]


def _edit_scenarios(
    scenarios: list[dict[str, Any]], selected: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_id = {row["scenario"]["id"]: VARIANTS.get(row["path_id"]) for row in selected}
    edited = deepcopy(scenarios)
    for scenario in edited:
        match by_id.get(scenario["id"]):
            case "EXPECTATION_MISMATCH":
                scenario["script"].append({"expect": {"says": ["intentionally wrong demo text"]}})
            case "ROUTE_DIVERGED":
                scenario["fixture"] = "three_accounts"
                scenario.pop("contact", None)
            case "ROUTE_STOPPED":
                scenario["script"] = scenario["script"][:1]
                scenario.pop("assert", None)
    return edited


def _body(response: httpx.Response) -> Any:
    assert response.is_success, response.text
    return response.json()


def _assert_prose_uses_labels(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        diagnosis = row["diagnosis"]
        if diagnosis is None:
            continue
        prose = (
            diagnosis["headline"],
            diagnosis["why"],
            *(text for fix in diagnosis["fixes"] for text in (fix["title"], fix["detail"])),
        )
        for text in prose:
            assert not re.search(r"\w+\.\w+_\w+|\bctx\.", text), (diagnosis["category"], text)
        for sentence in (
            diagnosis["headline"],
            diagnosis["why"],
            *(fix["detail"] for fix in diagnosis["fixes"]),
        ):
            assert sentence.endswith((".", "!", "?", "…")), (diagnosis["category"], sentence)
        for fix in diagnosis["fixes"]:
            fixture = fix["target"].get("fixture")
            if fixture:
                assert fix["detail"].count(fixture) <= 1, fix
                if diagnosis["category"] == "ROUTE_DIVERGED":
                    assert all(fixture not in text for text in prose), prose
        if row.get("reason") is not None:
            assert row["reason"] == diagnosis["headline"]


async def test_renew_reservation_author_prose_scan_with_a_real_adapter(
    container: Container, monkeypatch: pytest.MonkeyPatch, reserve_tenant: None
) -> None:
    configured = container.settings.model_copy(
        update={
            "builder": container.settings.builder.model_copy(
                update={"fixture_synthesizer": "tests.reserve.fixtures:create"}
            )
        }
    )
    container = replace(container, settings=configured)
    assert isinstance(load_fixture_synthesizer(configured), ReserveSynthesizer)
    outcomes: list[Synthesized | Unsatisfiable] = []
    original = ReserveSynthesizer.synthesize

    def record(
        self: ReserveSynthesizer, constraints: Sequence[dict[str, JsonValue]], base_hint: str | None
    ) -> Synthesized | Unsatisfiable:
        result = original(self, constraints, base_hint)
        outcomes.append(result)
        return result

    monkeypatch.setattr(ReserveSynthesizer, "synthesize", record)
    env = build_graph_validation_env(extension_hooks=[install])
    assert (await import_dir(container, DEMO_GRAPHS, env, activate=True)).ok
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    await loader.load()
    checker = SimulatorScenarioChecker(models=ModelSettings(google_api_key=None))
    services = build_builder_services(
        container, registry, loader, checker=checker, extension_hooks=[install]
    )
    runner = build_check_runner(container, checker, owner="prose-scan")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        draft = _body(
            await client.post(
                f"{EDITOR}/drafts",
                json={"graph_id": "renew_reservation", "kind": "ROOT", "from_version": 1},
            )
        )
        generated = _body(
            await client.post(
                f"{GRAPH}/suggestions:generate", json={"max_paths": 250, "use_model": False}
            )
        )
        assert outcomes, "The real adapter must execute, not merely be configured."
        assert any(row["diagnosis"] for row in generated)
        _assert_prose_uses_labels(generated)
        runnable = [row for row in generated if row["status"] != "UNDRIVABLE"]
        assert runnable
        for row in runnable[:3]:
            draft = _body(
                await client.post(
                    f"{EDITOR}/suggestions/{row['id']}:accept",
                    json={},
                    headers={"If-Match": f'"{draft["revision"]}"'},
                )
            )
        queued = await client.post(
            f"{GRAPH}/checks",
            json={"kind": "EXPLORE", "suggestion_ids": [row["id"] for row in runnable[:3]]},
        )
        assert queued.status_code == 202, queued.text
        await runner.run_once()
        report = _body(await client.get(queued.headers["Location"]))["report"]
        assert report["scenarios"]
        _assert_prose_uses_labels([*report["scenarios"], *report["findings"]])


async def test_renew_reservation_real_explore_and_gate_diagnoses(
    container: Container, reserve_tenant: None
) -> None:
    env = build_graph_validation_env(extension_hooks=[install])
    imported = await import_dir(container, DEMO_GRAPHS, env, activate=True)
    assert imported.ok, imported.outcomes
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    await loader.load()
    checker = SimulatorScenarioChecker(models=ModelSettings(google_api_key=None))
    services = build_builder_services(
        container, registry, loader, checker=checker, extension_hooks=[install]
    )
    runner = build_check_runner(container, checker, owner="diagnosis-test")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=router_app(services)),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        draft = _body(
            await client.post(
                f"{EDITOR}/drafts",
                json={"graph_id": "renew_reservation", "kind": "ROOT", "from_version": 1},
            )
        )
        spec = draft["spec"]
        fetch = spec["nodes"]["find_due"]
        fetch["calls"] = {
            "accounts": {
                "tool": "accounts.find_by_phone",
                "input": {"phone": "conversation.contact.mobile"},
            },
            **fetch["calls"],
        }
        edge = fetch["edges"]
        edge["error"] = [{"when": "1 / 0 > 0", "to": edge["error"]}, {"to": edge["error"]}]
        draft = _body(
            await client.put(
                GRAPH,
                json={"spec": spec, "layout": draft["layout"], "scenarios": draft["scenarios"]},
                headers={"If-Match": f'"{draft["revision"]}"'},
            )
        )
        generated = _body(
            await client.post(
                f"{GRAPH}/suggestions:generate", json={"max_paths": 250, "use_model": False}
            )
        )
        assert any(row["diagnosis"] for row in generated)
        _assert_prose_uses_labels(generated)
        selected = _select_suggestions(generated)
        for suggestion in selected[3:]:
            assert suggestion["diagnosis"]["headline"] == suggestion["reason"]
        fault_route = next(row for row in generated if row["path_id"] == "a341d7cd919aa4687e0c")
        passing_route = next(row for row in generated if row["path_id"] == "1b224455d1d9daceca62")
        retry_route = next(row for row in generated if row["path_id"] == "382a53c3f5f480143ebf")
        selected.extend((fault_route, passing_route, retry_route))
        for suggestion in [*selected[:3], fault_route, passing_route, retry_route]:
            draft = _body(
                await client.post(
                    f"{EDITOR}/suggestions/{suggestion['id']}:accept",
                    json={},
                    headers={"If-Match": f'"{draft["revision"]}"'},
                )
            )
        edited = _edit_scenarios(draft["scenarios"], selected)
        passing_scenario = next(
            row for row in edited if row["id"] == passing_route["scenario"]["id"]
        )
        del passing_scenario["generated"]["edges"]
        fault_scenario = next(row for row in edited if row["id"] == fault_route["scenario"]["id"])
        fault_scenario["script"].insert(
            0,
            {
                "fault": {
                    "tool": "reservations.list_due",
                    "kind": "business_error.NOT_FOUND",
                    "node": "find_due",
                }
            },
        )
        edited.append({**fault_scenario, "id": "gate-tool-failure", "generated": None})
        edited.append(
            {
                "id": "bad-fixture",
                "title": "Cannot load a missing fixture",
                "fixture": {"ref": "missing-test-data"},
                "script": [{"user": "hello"}],
            }
        )
        _body(
            await client.put(
                GRAPH,
                json={"spec": draft["spec"], "layout": draft["layout"], "scenarios": edited},
                headers={"If-Match": f'"{draft["revision"]}"'},
            )
        )
        queued = await client.post(
            f"{GRAPH}/checks",
            json={"kind": "EXPLORE", "suggestion_ids": [item["id"] for item in selected]},
        )
        assert queued.status_code == 202, queued.text
        await runner.run_once()
        report = _body(await client.get(queued.headers["Location"]))["report"]
        _assert_prose_uses_labels([*report["scenarios"], *report["findings"]])
        passing = next(item for item in report["scenarios"] if item["id"] == passing_scenario["id"])
        assert passing["status"] == "PASSED", passing["diagnosis"]
        assert passing["edges_taken"] == passing_route["scenario"]["generated"]["edges"]
        scenarios = {
            item["diagnosis"]["category"]: item
            for item in report["scenarios"]
            if item["diagnosis"] is not None
        }
        assert set(scenarios) == {*VARIANTS.values(), "UNHANDLED_TOOL_ERROR"}, scenarios
        for category, item in scenarios.items():
            diagnosis = item["diagnosis"]
            assert diagnosis["outcome"] == "FAILED", diagnosis
            assert diagnosis["headline"]
            assert diagnosis["why"]
            assert diagnosis["step"]["node"], diagnosis
            assert diagnosis["fixes"][0]["detail"], diagnosis
            assert len(diagnosis["evidence"]["transcript_tail"]) <= 8
            if category == "ROUTE_DIVERGED":
                assert diagnosis["step"]["expected_edge"] != diagnosis["step"]["taken_edge"]
                assert diagnosis["route"]["diverged_at"] is not None
                assert (
                    "went to 'Pick account' (Next) instead of 'Confirm one' (Next)"
                    in diagnosis["headline"]
                )
                assert "At 'Route by count'" in diagnosis["headline"]
                assert "the number of accounts == 1" in diagnosis["why"]
                assert "The last recorded count for accounts was 3" in diagnosis["why"]
                assert diagnosis["fixes"][0]["detail"] == (
                    "Change accounts in the fixture 'Customer with three accounts, one "
                    "reservation due each' so the workflow goes to 'Confirm one' (Next)."
                )
                assert diagnosis["fixes"][0]["target"]["fixture"] == "three_accounts"
                assert diagnosis["fixes"][0]["target"]["check"] == "ctx.accounts"
                assert "'Confirm one' (Next)" in diagnosis["fixes"][0]["detail"]
                prose = (
                    diagnosis["headline"],
                    diagnosis["why"],
                    *(text for fix in diagnosis["fixes"] for text in (fix["title"], fix["detail"])),
                )
                assert all("identify_account/" not in text and "->" not in text for text in prose)
            elif category == "EXPECTATION_MISMATCH":
                assert diagnosis["evidence"]["checks"][0]["check"] == "says"
                assert diagnosis["evidence"]["checks"][0]["actual"] == "no reply"
                assert diagnosis["fixes"][1]["action"] == "UPDATE_EXPECTATION"
                assert diagnosis["headline"] == (
                    "At 'Done not renewed', the workflow sent no reply, but the test expected it to "
                    "say 'intentionally wrong demo text'."
                )
                assert "after the customer pressed 'no'" in diagnosis["why"]
                assert "looked for 'intentionally wrong demo text' in replies" in diagnosis["why"]
                assert "from 'Confirm renewal' to 'Done not renewed' (No)" in diagnosis["why"]
                assert (
                    "send a reply containing 'intentionally wrong demo text' at 'Done not renewed'"
                    in (diagnosis["fixes"][0]["detail"])
                )
                assert "remove the requirement for a reply" in diagnosis["fixes"][1]["detail"]
                assert "Fixture:" not in diagnosis["fixes"][0]["detail"]
                target = diagnosis["fixes"][1]["target"]
                assert target["check"] == "says"
                assert target["entry_index"] == 5
                assert target["remove_check"] is True
                assert "suggested_value" not in target
            elif category == "UNHANDLED_TOOL_ERROR":
                assert diagnosis["step"]["node"] == "find_due"
                assert diagnosis["evidence"]["tool"] == "reservations.list_due"
                assert diagnosis["evidence"]["tool_error"] == "BUSINESS_REJECTION: NOT_FOUND"
                assert diagnosis["headline"] == "'List due' failed at 'Find due'."
                assert "NOT_FOUND" in diagnosis["why"]
                assert "error exit" in diagnosis["fixes"][0]["detail"]
                assert diagnosis["fixes"][0]["action"] == "EDIT_WORKFLOW"
        findings = [item["diagnosis"] for item in report["findings"]]
        duplicate = next(item for item in findings if item["category"] == "DUPLICATE_WRITE")
        assert duplicate["headline"] == "'Create' wrote more than once at 'Request renewal'."
        assert "2 calls" in duplicate["why"]
        assert duplicate["evidence"]["tool"] == "renewals.create"
        assert duplicate["fixes"][0]["target"]["node"] == "request_renewal"
        no_outcome = next(item for item in findings if item["category"] == "NO_OUTCOME")
        assert "Confirm one" in no_outcome["headline"]
        data = next(item for item in findings if item["category"] == "DATA_UNSATISFIABLE")
        assert (
            data["headline"]
            == "No fixture provides the required lock count value at 'After failure'."
        )
        assert "'After failure' needs more counter events" in data["why"]
        assert "required lock count value" in data["fixes"][0]["detail"]
        assert data["fixes"][0]["target"]["check"] == "ctx.lock.count"
        model = next(item for item in findings if item["category"] == "NEEDS_MODEL")
        assert model["headline"] == "'Ask hours' needs a model."
        assert "'Ask hours'" in model["why"]
        assert "GOOGLE_API_KEY" in model["fixes"][0]["detail"]
        assert report["diagnosis_summary"]["total"] == len(scenarios) + len(findings)

        queued = await client.post(f"{GRAPH}/checks", json={"scenario_ids": ["bad-fixture"]})
        assert queued.status_code == 202, queued.text
        await runner.run_once()
        gate = _body(await client.get(queued.headers["Location"]))["report"]
        _assert_prose_uses_labels([*gate["scenarios"], *gate["findings"]])
        (scenario,) = gate["scenarios"]
        diagnosis = scenario["diagnosis"]
        assert scenario["status"] == "FAILED"
        assert diagnosis["category"] == "INVALID_TEST_DATA"
        assert diagnosis["blame"] == "TEST_DATA"
        assert diagnosis["step"]["entry_kind"] == "start"
        assert diagnosis["fixes"][0]["action"] == "EDIT_TEST_DATA"
        assert diagnosis["fixes"][0]["target"]["fixture"] == "missing-test-data"
        assert "missing-test-data" in diagnosis["headline"]
        assert "was not found" in diagnosis["why"]
        assert gate["diagnosis_summary"]["total"] == 1

        queued = await client.post(f"{GRAPH}/checks", json={"scenario_ids": ["gate-tool-failure"]})
        assert queued.status_code == 202, queued.text
        await runner.run_once()
        gate = _body(await client.get(queued.headers["Location"]))["report"]
        _assert_prose_uses_labels([*gate["scenarios"], *gate["findings"]])
        (scenario,) = gate["scenarios"]
        diagnosis = scenario["diagnosis"]
        assert scenario["status"] == "FAILED"
        assert diagnosis["category"] == "UNHANDLED_TOOL_ERROR", diagnosis
        assert diagnosis["evidence"]["tool"] == "reservations.list_due"
        assert diagnosis["step"]["node"] == "find_due"
        assert diagnosis["fixes"][0]["action"] == "EDIT_WORKFLOW"
        assert gate["findings"] == []

        schema = _body(await client.get("/openapi.json"))["components"]["schemas"]
        assert "Diagnosis" in schema
        assert "suggested_value" in schema["FixTarget"]["properties"]
        assert schema["FixTarget"]["properties"]["remove_check"]["type"] == "boolean"
        for model in ("ScenarioReportOut", "FindingOut", "SuggestionOut"):
            assert {"$ref": "#/components/schemas/Diagnosis"} in schema[model]["properties"][
                "diagnosis"
            ]["anyOf"]
