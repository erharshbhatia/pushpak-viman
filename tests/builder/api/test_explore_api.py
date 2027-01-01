from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    ScenarioReport,
    ScenarioStatus,
)
from simulator.loader import parse_scenarios
from simulator.spec.scenario import TestSuite
from tests.builder.api.conftest import PREFIX, SCENARIOS, BuilderApi


async def test_explore_runs_only_suggestions_and_never_changes_publish_gate(
    api: BuilderApi,
) -> None:
    assert (await api.draft()).is_success
    assert (await api.save("toy_survey", 1, scenarios=SCENARIOS)).is_success
    url = f"{PREFIX}/drafts/toy_survey"
    suggestions = (await api.client.post(f"{url}/suggestions:generate", json={})).json()
    suggestion = next(row for row in suggestions if row["status"] == "NEW")
    generated = suggestion["scenario"]
    payload = {"kind": "EXPLORE", "suggestion_ids": [suggestion["id"]]}

    async def run_explore(candidate: CheckCandidate) -> CheckReport:
        assert candidate.follow_path
        assert candidate.scenarios == (generated,)
        return CheckReport.of(
            [
                ScenarioReport(
                    scenario_id=generated["id"],
                    title=generated["title"],
                    status=ScenarioStatus.PASSED,
                    edges_taken=tuple(generated["generated"]["edges"]),
                )
            ]
        )

    api.checker.behaviour = run_explore
    requested = await api.client.post(f"{url}/checks", json=payload)
    assert requested.status_code == 202, requested.text
    assert requested.json()["suggestion_ids"] == payload["suggestion_ids"]
    tick = await api.runner().run_once()
    assert tick.finished is not None
    assert tick.finished.report is not None
    report = tick.finished.report
    assert report["status"] == "PASSED"
    coverage = report["coverage"]
    assert isinstance(coverage, dict)
    assert coverage["covered_edges"]
    assert (await api.client.get(f"{url}/coverage")).json() == coverage
    blocked = await api.client.post(f"{url}/publish", json={"revision": 2})
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["code"] == "CHECK_MISSING"

    async def passing_gate(candidate: CheckCandidate) -> CheckReport:
        assert not candidate.follow_path
        assert candidate.scenarios == tuple(SCENARIOS)
        return CheckReport.of(
            [
                ScenarioReport(
                    scenario_id="gate",
                    title="Gate",
                    status=ScenarioStatus.PASSED,
                )
            ]
        )

    api.checker.behaviour = passing_gate
    await api.passed_check("toy_survey")
    assert (await api.client.post(f"{url}/checks", json=payload)).status_code == 202
    published = await api.client.post(f"{url}/publish", json={"revision": 2})
    assert published.status_code == 201, published.text


async def test_explore_accepts_the_same_route_from_both_criteria(api: BuilderApi) -> None:
    assert (await api.draft()).is_success
    url = f"{PREFIX}/drafts/toy_survey"
    by_criterion = []
    for criterion in ("EDGES", "SIMPLE_PATHS"):
        response = await api.client.post(
            f"{url}/suggestions:generate", json={"criterion": criterion}
        )
        assert response.is_success, response.text
        by_criterion.append({s["path_id"]: s for s in response.json() if s["status"] == "NEW"})
    common = next(iter(by_criterion[0].keys() & by_criterion[1].keys()))
    selected = [rows[common] for rows in by_criterion]
    assert isinstance(
        parse_scenarios([s["scenario"] for s in selected], file="generated"), TestSuite
    )
    queued = await api.client.post(
        f"{url}/checks", json={"kind": "EXPLORE", "suggestion_ids": [s["id"] for s in selected]}
    )
    assert queued.status_code == 202, queued.text


async def test_explore_names_the_stale_route_and_edited_draft(api: BuilderApi) -> None:
    draft = await api.draft()
    assert draft.is_success, draft.text
    url = f"{PREFIX}/drafts/toy_survey"
    generated = await api.client.post(f"{url}/suggestions:generate", json={})
    assert generated.is_success, generated.text
    suggestion = next(row for row in generated.json() if row["status"] == "NEW")
    spec = draft.json()["spec"]
    spec["graph"]["title"] = "Edited survey"
    saved = await api.save("toy_survey", 1, spec=spec)
    assert saved.is_success, saved.text

    queued = await api.client.post(
        f"{url}/checks", json={"kind": "EXPLORE", "suggestion_ids": [suggestion["id"]]}
    )
    assert queued.status_code == 202, queued.text
    await api.runner().run_once()
    report = (await api.client.get(queued.headers["Location"])).json()["report"]
    (finding,) = report["findings"]
    diagnosis = finding["diagnosis"]
    assert diagnosis["category"] == "STALE_TEST"
    assert suggestion["scenario"]["title"] in diagnosis["headline"]
    assert "before the current draft was edited" in diagnosis["why"]
    assert finding["path_id"] == suggestion["path_id"]
