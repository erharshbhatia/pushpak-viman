from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    ScenarioReport,
    ScenarioStatus,
)
from tests.builder.api.conftest import PREFIX, SCENARIOS, BuilderApi


async def test_paths_and_initial_coverage(api: BuilderApi) -> None:
    draft = await api.draft()
    assert draft.is_success, draft.text
    routes = await api.client.get(f"{PREFIX}/drafts/toy_survey/paths", params={"max_paths": 1})
    assert routes.status_code == 200, routes.text
    assert routes.headers["X-Paths-Truncated"] == "true"
    (route,) = routes.json()
    assert route["criterion"] == "EDGES"
    assert route["steps"][0]["edge"]["id"]
    full_routes = await api.client.get(f"{PREFIX}/drafts/toy_survey/paths")
    assert full_routes.headers["X-Paths-Truncated"] == "false"

    draft_coverage = await api.client.get(f"{PREFIX}/drafts/toy_survey/coverage")
    version_coverage = await api.client.get(f"{PREFIX}/graphs/toy_survey/versions/1/coverage")
    assert draft_coverage.status_code == version_coverage.status_code == 200
    assert draft_coverage.json() == version_coverage.json()
    coverage = draft_coverage.json()
    assert coverage["covered_edges"] == 0
    assert coverage["total_edges"] == len(coverage["uncovered_edges"]) > 0


async def test_missing_draft_and_invalid_limit(api: BuilderApi) -> None:
    url = f"{PREFIX}/drafts/absent/paths"
    assert (await api.client.get(url)).status_code == 404
    assert (await api.client.get(url, params={"k": -1})).status_code == 422


async def test_paths_rejects_unrecognized_query_parameters(api: BuilderApi) -> None:
    assert (await api.draft()).is_success
    url = f"{PREFIX}/drafts/toy_survey/paths"
    response = await api.client.get(url, params={"max_routes": 0})
    assert response.status_code == 422
    assert response.json()["diagnostics"][0]["yaml_path"] == "query.max_routes"


async def test_coverage_uses_only_the_report_for_the_current_revision(api: BuilderApi) -> None:
    assert (await api.draft()).is_success
    assert (await api.save("toy_survey", 1, scenarios=SCENARIOS)).is_success
    url = f"{PREFIX}/drafts/toy_survey"
    routes = await api.client.get(f"{url}/paths", params={"max_paths": 1})
    edge = routes.json()[0]["steps"][0]["edge"]["id"]

    async def behaviour(candidate: CheckCandidate) -> CheckReport:
        return CheckReport.of(
            (
                ScenarioReport(
                    scenario_id="T1",
                    title=candidate.graph_id,
                    status=ScenarioStatus.PASSED,
                    edges_taken=(edge, "elsewhere->off_graph:next"),
                ),
            )
        )

    api.checker.behaviour = behaviour
    await api.passed_check("toy_survey")
    measured = (await api.client.get(f"{url}/coverage")).json()
    assert measured["covered_edges"] == 1
    assert edge not in measured["uncovered_edges"]
    assert (await api.save("toy_survey", 2)).is_success
    assert (await api.client.get(f"{url}/coverage")).json()["covered_edges"] == 0
