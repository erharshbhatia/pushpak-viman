"""The simulator's `ScenarioChecker`: scenario syntax, and checks of root and
subgraph candidates in an isolated world (memory store, the tenant's in-process mock).

The worlds here are buttons only (`graphs/sim_rate` calls `graphs/sim_stars@1`), so no turn
reaches a model and no `GOOGLE_API_KEY` is needed; `test_checker_graphs.py` runs the
repository's own graphs.
"""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from engine.application.builder.findings import FindingKind
from engine.application.builder.generation import GenerationWorld, ScenarioSynthesizer
from engine.application.builder.importing import plan_import
from engine.application.builder.ports import CheckCandidate, ScenarioStatus
from engine.bootstrap import build_graph_validation_env
from engine.domain.graph_check import CheckRunStatus
from engine.domain.graph_record import GraphKindName, PublishedGraph
from engine.domain.values import JsonValue
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.analysis.paths import enumerate_paths
from engine.graph.loader import load_graph_file
from engine.runtime.graphs import published_graph
from engine.settings import ModelSettings
from simulator.checker import SimulatorScenarioChecker, create, pin_candidate
from simulator.harness.driver import NO_MODEL_KEY
from tests.conftest import make_settings

GRAPHS = Path(__file__).parent / "graphs"
REPO_GRAPHS = Path(__file__).parents[3] / "graphs"
AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)


def _json(path: Path) -> dict[str, JsonValue]:
    """A YAML file as the JSON a builder draft would hold."""
    document = load_graph_file(path)
    assert not isinstance(document, list), document
    data: dict[str, JsonValue] = json.loads(json.dumps(document.data))
    return data


def _scenarios(path: Path) -> tuple[JsonValue, ...]:
    scenarios = _json(path)["scenarios"]
    assert isinstance(scenarios, list)
    return tuple(scenarios)


def _row(graph_dir: Path) -> PublishedGraph:
    """The stored row of one graph of `graph_dir.parent`, as `rengine graph import` writes it."""
    plan = plan_import(graph_dir.parent, build_graph_validation_env())
    assert not plan.rejected, plan.rejected
    [candidate] = [c for c in plan.candidates if c.graph.id == graph_dir.name]
    return published_graph(candidate.graph, tenant_id="default", now=AT, published_by="t")


def _replace_text(spec: dict[str, JsonValue], old: str, new: str) -> dict[str, JsonValue]:
    changed: dict[str, JsonValue] = json.loads(json.dumps(spec).replace(old, new))
    return changed


def _checker(models: ModelSettings | None = None) -> SimulatorScenarioChecker:
    return SimulatorScenarioChecker(models=models or ModelSettings())


def _root_candidate(
    spec: dict[str, JsonValue] | None = None, scenarios: tuple[JsonValue, ...] | None = None
) -> CheckCandidate:
    return CheckCandidate(
        graph_id="sim_rate",
        kind=GraphKindName.ROOT,
        base_version=1,
        install_version=2,
        spec=spec or _json(GRAPHS / "sim_rate" / "graph.yaml"),
        scenarios=scenarios or _scenarios(GRAPHS / "sim_rate" / "tests.yaml"),
    )


def _stars_candidate(
    spec: dict[str, JsonValue], scenarios: tuple[JsonValue, ...] | None = None
) -> CheckCandidate:
    return CheckCandidate(
        graph_id="sim_stars",
        kind=GraphKindName.SUBGRAPH,
        base_version=1,
        install_version=1,
        spec=spec,
        scenarios=scenarios or _scenarios(GRAPHS / "sim_stars" / "tests.yaml"),
    )


# --- validate -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tests_yaml", sorted(REPO_GRAPHS.glob("*/tests.yaml")), ids=lambda p: p.parent.name
)
def test_every_repository_scenario_is_valid(tests_yaml: Path) -> None:
    assert _checker().validate(_scenarios(tests_yaml)) == []


@pytest.mark.parametrize(
    ("scenarios", "path", "message"),
    [
        ([{"title": "t", "script": [{"user": "hi"}]}], "scenarios[0].id", "missing"),
        ([{"id": "A", "title": "t", "script": []}], "scenarios[0].script", "at least 1"),
        ([{"id": "A", "title": "t", "script": [{"shout": "hi"}]}], "scenarios[0].script[0]", ""),
        (
            [{"id": "A", "title": "t", "colour": "red", "script": [{"user": "hi"}]}],
            "scenarios[0].colour",
            "unknown key",
        ),
        (["not a scenario"], "scenarios[0]", ""),
        ([], "scenarios", "at least 1"),
    ],
)
def test_malformed_scenarios_are_reported_by_path(
    scenarios: list[JsonValue], path: str, message: str
) -> None:
    diagnostics = _checker().validate(scenarios)

    assert diagnostics, "expected a diagnostic"
    assert all(d.is_error and d.code == "SCENARIO" for d in diagnostics)
    assert any(d.yaml_path == path and message in d.message for d in diagnostics), diagnostics


def test_duplicate_scenario_ids_are_reported() -> None:
    scenario: JsonValue = {"id": "A", "title": "t", "script": [{"user": "hi"}]}

    diagnostics = _checker().validate([scenario, scenario])

    assert any("used twice" in d.message for d in diagnostics), diagnostics


def test_the_factory_uses_the_engine_model_settings() -> None:
    checker = create(make_settings())

    assert isinstance(checker, SimulatorScenarioChecker)


# --- run ------------------------------------------------------------------------------------


async def test_a_root_candidate_runs_as_its_next_version_and_passes() -> None:
    report = await _checker().run(_root_candidate(), [_row(GRAPHS / "sim_stars")], active={})

    assert report.status is CheckRunStatus.PASSED, report
    assert report.installed_as == "sim_rate@2"
    [scenario] = report.scenarios
    assert (scenario.scenario_id, scenario.status, scenario.model_calls) == (
        "R1",
        ScenarioStatus.PASSED,
        0,
    )
    assert json.loads(json.dumps(report.to_json()))["status"] == "PASSED"


async def test_generated_button_routes_pass_without_gemini() -> None:
    world = load_coverage_world(GRAPHS / "sim_rate", build_graph_validation_env())
    paths = enumerate_paths(world.graph, subgraphs=world.subgraphs)
    scenarios: list[JsonValue] = []
    for path in paths:
        generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
        if generated.reason is None:
            scenarios.append(dict(generated.scenario))
    assert scenarios
    report = await _checker().run(
        _root_candidate(scenarios=tuple(scenarios)),
        [_row(GRAPHS / "sim_stars")],
        active={},
    )
    assert report.status is CheckRunStatus.PASSED, report
    assert {scenario.model_calls for scenario in report.scenarios} == {0}


async def test_explore_follows_generated_edges_and_reports_the_first_difference() -> None:
    world = load_coverage_world(GRAPHS / "sim_rate", build_graph_validation_env())
    path = enumerate_paths(world.graph, subgraphs=world.subgraphs)[0]
    scenario = dict(ScenarioSynthesizer().from_path(path, GenerationWorld(world)).scenario)
    candidate = replace(_root_candidate(scenarios=(scenario,)), follow_path=True)
    dependencies = [_row(GRAPHS / "sim_stars")]
    checker = _checker()
    result = await checker.run(candidate, dependencies, active={})
    assert result.status is CheckRunStatus.PASSED, result.findings
    assert result.findings == ()

    metadata = scenario["generated"]
    assert isinstance(metadata, dict)
    edges = metadata["edges"]
    assert isinstance(edges, list)
    metadata["edges"] = ["wrong->route:next", *edges[1:]]
    diverted = await checker.run(candidate, dependencies, active={})
    assert diverted.status is CheckRunStatus.FAILED
    (finding,) = diverted.findings
    assert finding.kind is FindingKind.UNEXPECTED_END
    assert finding.path_id == path.id
    assert "'Route' (Next)" in finding.message
    assert finding.explanation.step is not None
    assert finding.explanation.step.expected_edge == "wrong->route:next"

    metadata["edges"] = edges[:-1]
    continued = await checker.run(candidate, dependencies, active={})
    (finding,) = continued.findings
    assert finding.explanation.category == "UNEXPECTED_END"
    assert finding.node is not None
    assert finding.explanation.step is not None
    assert finding.explanation.step.node_label is not None
    assert finding.explanation.step.node_label in finding.explanation.headline


async def test_explore_diagnosis_names_the_wait_that_outlived_the_script() -> None:
    (seed,) = _scenarios(GRAPHS / "sim_rate" / "tests.yaml")
    assert isinstance(seed, dict)
    script = seed["script"]
    assert isinstance(script, list)
    scenario: dict[str, JsonValue] = {
        **seed,
        "script": script[:4],
        "assert": None,
        "generated": {"path_id": "waiting", "criterion": "EDGES"},
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["thank"] = {
        "type": "WAIT_TIMER",
        "title": "Wait before thanking",
        "duration": "5m",
        "edges": {"next": "done_happy"},
    }
    candidate = replace(_root_candidate(spec, scenarios=(scenario,)), follow_path=True)
    report = await _checker().run(candidate, [_row(GRAPHS / "sim_stars")], active={})
    finding = next(item for item in report.findings if item.kind is FindingKind.WAIT_NEVER_ENDS)
    assert "thank" in finding.explanation.headline
    assert "WAITING_TIMER" in finding.explanation.why


async def test_explore_diagnosis_names_the_node_that_hit_the_visit_limit() -> None:
    (seed,) = _scenarios(GRAPHS / "sim_rate" / "tests.yaml")
    assert isinstance(seed, dict)
    script = seed["script"]
    assert isinstance(script, list)
    scenario: dict[str, JsonValue] = {
        **seed,
        "script": script[:2],
        "assert": None,
        "generated": {"path_id": "bounded-loop", "criterion": "EDGES"},
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    spec["entry"] = "initialize"
    spec["context"] = {"n": {"type": "int", "source": "COMPUTED"}}
    spec["nodes"] = {
        "initialize": {"type": "SET", "set": {"ctx.n": 0}, "edges": {"next": "count"}},
        "count": {"type": "SET", "set": {"ctx.n": "ctx.n + 1"}, "edges": {"next": "again"}},
        "again": {
            "type": "BRANCH",
            "edges": {
                "next": [{"when": "ctx.n < 300", "to": "count"}, {"to": "done"}],
            },
        },
        "done": {"type": "COMPLETE", "outcome": "DONE"},
    }
    spec.pop("defaults")
    candidate = replace(_root_candidate(spec, scenarios=(scenario,)), follow_path=True)
    report = await _checker().run(candidate, [], active={})
    assert any(item.kind is FindingKind.LOOP_LIMIT for item in report.findings), report
    finding = next(item for item in report.findings if item.kind is FindingKind.LOOP_LIMIT)
    assert finding.node in {"count", "again"}
    assert finding.explanation.step is not None
    assert finding.explanation.step.node_label is not None
    assert finding.explanation.step.node_label in finding.explanation.headline
    assert "VISIT_BUDGET_EXCEEDED" in finding.explanation.why


async def test_a_changed_template_fails_the_says_expectation() -> None:
    spec = _replace_text(_json(GRAPHS / "sim_rate" / "graph.yaml"), "Thank you", "Cheers")

    report = await _checker().run(_root_candidate(spec), [_row(GRAPHS / "sim_stars")], active={})

    assert report.status is CheckRunStatus.FAILED, report
    [scenario] = report.scenarios
    assert scenario.status is ScenarioStatus.FAILED
    assert any("Thank you" in failure for failure in scenario.failures), scenario.failures
    assert scenario.diagnosis is not None
    assert "workflow replied with 'Cheers" in scenario.diagnosis.headline
    assert "say 'Thank you'" in scenario.diagnosis.headline
    assert "looked for 'Thank you' in replies" in scenario.diagnosis.why


async def test_last_edge_diagnosis_distinguishes_automatic_edges_from_resuming() -> None:
    scenario: JsonValue = {
        "id": "R1",
        "title": "Check the first pause",
        "fixture": "healthy",
        "contact": {"channel": "CLI", "mobile": "5550100001"},
        "script": [
            {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
            {"user": {"button": "SIM_RATE"}},
            {"expect": {"last_edge": "yes"}},
        ],
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    spec["entry"] = "intro"
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["intro"] = {"type": "RESPOND", "message": "thanks", "edges": {"next": "ask"}}
    report = await _checker().run(
        _root_candidate(spec, scenarios=(scenario,)), [_row(GRAPHS / "sim_stars")], active={}
    )
    (result,) = report.scenarios
    assert result.status is ScenarioStatus.FAILED
    assert "intro->ask:next" in result.edges_taken
    assert result.diagnosis is not None
    assert "the workflow has not resumed from a pause" in result.diagnosis.headline
    assert "resumed from a pause" in result.diagnosis.why
    assert "remove the required resume exit" in result.diagnosis.fixes[1].detail
    assert "suggested_value" not in result.diagnosis.fixes[1].target.model_dump(mode="json")


async def test_last_edge_diagnosis_names_the_prompt_expiry_destination() -> None:
    scenario: JsonValue = {
        "id": "R1",
        "title": "Check an expired prompt",
        "fixture": "healthy",
        "contact": {"channel": "CLI", "mobile": "5550100001"},
        "script": [
            {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
            {"user": {"button": "SIM_RATE"}},
            {"advance": "25h"},
            {"expect": {"last_edge": "yes"}},
        ],
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["done_expired"] = {"type": "COMPLETE", "title": "Rating expired", "outcome": "EXPIRED"}
    report = await _checker().run(
        _root_candidate(spec, scenarios=(scenario,)), [_row(GRAPHS / "sim_stars")], active={}
    )
    (result,) = report.scenarios
    assert result.status is ScenarioStatus.FAILED
    assert any(edge.endswith("->done_expired:prompt_expiry") for edge in result.edges_taken)
    assert result.diagnosis is not None
    message = "the prompt expired and the workflow went to 'Rating expired'"
    assert message in result.diagnosis.headline
    assert message in result.diagnosis.why
    assert "suggested_value" not in result.diagnosis.fixes[1].target.model_dump(mode="json")


async def test_wrong_button_diagnosis_names_the_button_and_offered_choices() -> None:
    cases = _scenarios(GRAPHS / "sim_rate" / "tests.yaml")
    seed = cases[0]
    assert isinstance(seed, dict)
    script = seed["script"]
    assert isinstance(script, list)
    scenario: dict[str, JsonValue] = {
        **seed,
        "script": [*script[:1], {"user": {"button": "WRONG"}}],
    }
    report = await _checker().run(
        _root_candidate(scenarios=(scenario,)), [_row(GRAPHS / "sim_stars")], active={}
    )
    (result,) = report.scenarios
    assert result.diagnosis is not None
    assert result.diagnosis.category == "ACTION_REFUSED"
    assert "WRONG" in result.diagnosis.headline
    assert "buttons shown:" in result.diagnosis.why
    assert "WRONG" in result.diagnosis.fixes[0].detail


async def test_guard_failure_does_not_blame_an_optional_fetch_read() -> None:
    scenario: JsonValue = {
        "id": "R1",
        "title": "Fail a FETCH guard after an optional read",
        "fixture": "healthy",
        "contact": {"channel": "CLI", "mobile": "5550100001"},
        "script": [
            {
                "fault": {
                    "tool": "accounts.find",
                    "kind": "business_error.NOT_FOUND",
                    "node": "load",
                }
            },
            {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
            {"user": {"button": "SIM_RATE"}},
            {"expect": {"status": "AWAITING_INPUT"}},
        ],
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    spec["entry"] = "load"
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["load"] = {
        "type": "FETCH",
        "calls": {
            "accounts": {
                "tool": "accounts.find",
                "input": {"identifier": "conversation.contact.mobile"},
                "optional": True,
            }
        },
        "edges": {
            "next": [{"when": "1 / 0 > 0", "to": "ask"}, {"to": "ask"}],
            "error": "done_expired",
        },
    }
    report = await _checker().run(
        _root_candidate(spec, scenarios=(scenario,)), [_row(GRAPHS / "sim_stars")], active={}
    )
    (result,) = report.scenarios
    assert result.status is ScenarioStatus.FAILED
    assert result.diagnosis is not None
    assert result.diagnosis.category == "EXPECTATION_MISMATCH"
    assert "the workflow was stopped with an error" in result.diagnosis.headline
    assert result.diagnosis.evidence.tool is None


async def test_unmatched_policy_diagnosis_does_not_invent_a_rule_name() -> None:
    scenario: JsonValue = {
        "id": "R1",
        "title": "Evaluate a policy with no matching rule",
        "fixture": "healthy",
        "contact": {"channel": "CLI", "mobile": "5550100001"},
        "script": [
            {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
            {"user": {"button": "SIM_RATE"}},
        ],
        "assert": {"decisions": {"eligibility": "allowed"}},
    }
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    spec["entry"] = "evaluate"
    spec["policies"] = {"eligibility": {"rules": [{"id": "allowed", "when": "false", "then": {}}]}}
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["evaluate"] = {
        "type": "DECIDE",
        "policy": "eligibility",
        "save_as": "ctx.eligibility",
        "edges": {"next": "ask", "unknown": "done_expired"},
    }
    report = await _checker().run(
        _root_candidate(spec, scenarios=(scenario,)), [_row(GRAPHS / "sim_stars")], active={}
    )
    (result,) = report.scenarios
    assert result.status is ScenarioStatus.FAILED
    assert "evaluate->done_expired:unknown" in result.edges_taken
    assert result.failure is not None
    assert "but no rule matched" in result.failure
    assert result.diagnosis is not None
    assert "no rule matched in the 'eligibility' decision" in result.diagnosis.headline
    assert "no rule matched in the 'eligibility' decision" in result.diagnosis.why
    fix = result.diagnosis.fixes[1]
    assert "remove the requirement for the 'eligibility' decision" in fix.detail
    assert "suggested_value" not in fix.target.model_dump(mode="json")


async def test_a_subgraph_candidate_stands_in_for_its_base_version_under_its_caller() -> None:
    """The stored caller `sim_rate@1` pins `sim_stars@1`; the candidate replaces it."""
    spec = _replace_text(
        _json(GRAPHS / "sim_stars" / "graph.yaml"), "Are you happy", "Are you pleased"
    )
    new_scenarios = tuple(
        json.loads(
            json.dumps(_scenarios(GRAPHS / "sim_stars" / "tests.yaml")).replace(
                "Are you happy", "Are you pleased"
            )
        )
    )
    caller = _row(GRAPHS / "sim_rate")
    stored_stars = _row(GRAPHS / "sim_stars")

    new_text = await _checker().run(
        _stars_candidate(spec, new_scenarios), [caller, stored_stars], active={"sim_rate": 1}
    )
    old_text = await _checker().run(
        _stars_candidate(spec), [caller, stored_stars], active={"sim_rate": 1}
    )

    assert new_text.status is CheckRunStatus.PASSED, new_text
    assert new_text.installed_as == "sim_stars@1"
    assert new_text.scenarios[0].edges_taken
    assert all("/" not in edge for edge in new_text.scenarios[0].edges_taken)
    assert old_text.status is CheckRunStatus.FAILED, old_text


async def test_a_caller_pinning_a_different_subgraph_version_does_not_add_coverage() -> None:
    spec = _json(GRAPHS / "sim_stars" / "graph.yaml")
    caller = _row(GRAPHS / "sim_rate")
    caller = replace(caller, spec=_replace_text(dict(caller.spec), "sim_stars@1", "sim_stars@2"))
    header = spec["graph"]
    assert isinstance(header, dict)
    stored = replace(
        _row(GRAPHS / "sim_stars"),
        version=2,
        spec={**spec, "graph": {**header, "version": 2}},
    )
    report = await _checker().run(_stars_candidate(spec), [caller, stored], active={"sim_rate": 1})
    assert report.status is CheckRunStatus.PASSED, report
    assert report.scenarios[0].edges_taken == ()


async def test_a_stand_in_that_does_not_compile_is_an_error() -> None:
    spec = _replace_text(
        _json(GRAPHS / "sim_stars" / "graph.yaml"), "Are you happy", "Are you {{ happy"
    )

    report = await _checker().run(
        _stars_candidate(spec), [_row(GRAPHS / "sim_rate")], active={"sim_rate": 1}
    )

    assert report.status is CheckRunStatus.ERROR, report
    assert report.error is not None
    assert report.error.startswith("sim_stars@1 did not compile")
    assert report.scenarios == ()


async def test_callers_that_fail_validation_against_a_stand_in_are_noted() -> None:
    """Removing an outcome the caller routes on is a lint error of the caller (V016); the
    world still loads it (tolerant load) and the report says so."""
    spec = _json(GRAPHS / "sim_stars" / "graph.yaml")
    interface = spec["interface"]
    nodes = spec["nodes"]
    assert isinstance(interface, dict)
    assert isinstance(nodes, dict)
    interface["outcomes"] = ["HAPPY"]
    nodes["unhappy"] = {"type": "COMPLETE", "outcome": "HAPPY"}

    report = await _checker().run(
        _stars_candidate(spec), [_row(GRAPHS / "sim_rate")], active={"sim_rate": 1}
    )

    assert any(note.startswith("sim_rate@1 fails validation") for note in report.notes), report


async def test_a_candidate_that_does_not_parse_is_an_error() -> None:
    spec = _json(GRAPHS / "sim_rate" / "graph.yaml")
    spec["nodes"] = "not nodes"

    report = await _checker().run(_root_candidate(spec), [_row(GRAPHS / "sim_stars")], active={})

    assert report.status is CheckRunStatus.ERROR
    assert report.error is not None
    assert report.error.startswith("the candidate does not parse")


async def test_invalid_scenarios_are_an_error_without_building_a_world() -> None:
    report = await _checker().run(
        _root_candidate(scenarios=({"id": "A"},)), [_row(GRAPHS / "sim_stars")], active={}
    )

    assert report.status is CheckRunStatus.ERROR
    assert report.error is not None
    assert report.error.startswith("the scenarios are invalid")


async def test_a_scenario_that_needs_a_model_without_a_key_is_an_error() -> None:
    """No fake model, ever; without GOOGLE_API_KEY there is no verdict."""
    needs_model: tuple[JsonValue, ...] = (
        {
            "id": "M1",
            "title": "free text needs the binding agent",
            "fixture": "healthy",
            "contact": {"channel": "CLI", "mobile": "5550100001"},
            "script": [
                {"user": "hello, I would like to tell you how I feel about the service"},
                {"expect": {"cursor": "sim_stars/ask_happy"}},
            ],
        },
    )

    report = await _checker(ModelSettings(google_api_key=None)).run(
        _root_candidate(scenarios=needs_model), [_row(GRAPHS / "sim_stars")], active={}
    )

    assert report.status is CheckRunStatus.ERROR, report
    [scenario] = report.scenarios
    assert scenario.model_blocked
    assert any(NO_MODEL_KEY in failure for failure in scenario.failures), scenario.failures
    assert "GOOGLE_API_KEY is not set" in report.notes
    assert scenario.diagnosis is not None
    assert "free text needs the binding agent" in scenario.diagnosis.headline
    assert scenario.diagnosis.fixes[0].target.setting == "GOOGLE_API_KEY"


def test_a_pinned_root_candidate_is_pinned_at_its_installed_version() -> None:
    settings = make_settings()
    emergency = replace_candidate("emergency", GraphKindName.ROOT)
    other = replace_candidate("sim_rate", GraphKindName.ROOT)

    assert pin_candidate(settings, emergency).conversation.emergency_graph == "emergency@2"
    assert pin_candidate(settings, emergency).conversation.handoff_graph == "handoff@1"
    assert pin_candidate(settings, other) is settings


def replace_candidate(graph_id: str, kind: GraphKindName) -> CheckCandidate:
    return CheckCandidate(
        graph_id=graph_id, kind=kind, base_version=1, install_version=2, spec={}, scenarios=()
    )


# --- standalone subgraph scenarios -------------------------------------

S1: dict[str, JsonValue] = {
    "id": "S1",
    "title": "The subgraph alone; the customer is happy",
    "input": {},
    "script": [
        {"expect": {"cursor": "sim_stars/ask_happy", "says": ["Are you happy"]}},
        {"user": {"button": "yes"}},
        {"expect": {"status": "COMPLETED", "says": ["finished with outcome HAPPY"]}},
    ],
    "assert": {"outcome": "HAPPY", "visited": ["sim_stars/happy"]},
}
S2: dict[str, JsonValue] = {
    "id": "S2",
    "title": "The subgraph alone; the customer is unhappy",
    "input": {},
    "script": [{"user": {"button": "no"}}],
    "assert": {"outcome": "UNHAPPY", "visit_count": {"sim_stars/unhappy": 1}},
}


def _new_stars(scenarios: tuple[JsonValue, ...]) -> CheckCandidate:
    """`sim_stars` as a brand-new subgraph: no base version, so nothing stored pins it."""
    return CheckCandidate(
        graph_id="sim_stars",
        kind=GraphKindName.SUBGRAPH,
        base_version=None,
        install_version=1,
        spec=_json(GRAPHS / "sim_stars" / "graph.yaml"),
        scenarios=scenarios,
    )


async def test_a_new_subgraph_passes_with_standalone_scenarios_and_no_caller() -> None:
    """No root pins the new subgraph, yet its check passes."""
    report = await _checker().run(_new_stars((S1, S2)), [], active={})

    assert report.status is CheckRunStatus.PASSED, report
    assert report.installed_as == "sim_stars@1"
    assert report.scenarios[0].edges_taken
    assert all("/" not in edge for edge in report.scenarios[0].edges_taken)
    assert [(s.scenario_id, s.status, s.model_calls) for s in report.scenarios] == [
        ("S1", ScenarioStatus.PASSED, 0),
        ("S2", ScenarioStatus.PASSED, 0),
    ]


async def test_assert_outcome_reads_the_subgraphs_outcome() -> None:
    wrong: dict[str, JsonValue] = {**S2, "assert": {"outcome": "HAPPY"}}

    report = await _checker().run(_new_stars((wrong,)), [], active={})

    assert report.status is CheckRunStatus.FAILED, report
    [scenario] = report.scenarios
    assert any("UNHAPPY" in failure for failure in scenario.failures), scenario.failures


async def test_a_suite_mixes_caller_and_standalone_scenarios_in_order() -> None:
    """The stand-in (base version 1) runs ST1 through the stored caller and S1 alone."""
    [through] = _scenarios(GRAPHS / "sim_stars" / "tests.yaml")
    spec = _json(GRAPHS / "sim_stars" / "graph.yaml")

    report = await _checker().run(
        _stars_candidate(spec, (S1, through)),
        [_row(GRAPHS / "sim_rate"), _row(GRAPHS / "sim_stars")],
        active={"sim_rate": 1},
    )

    assert report.status is CheckRunStatus.PASSED, report
    assert [s.scenario_id for s in report.scenarios] == ["S1", "ST1"]


@pytest.mark.parametrize(
    ("candidate", "message"),
    [
        (_root_candidate(scenarios=(S1,)), "`input:` runs a subgraph standalone"),
        (_new_stars(({**S1, "input": {"colour": "red"}},)), "the subgraph has no input colour"),
    ],
    ids=["input on a root", "unknown input"],
)
async def test_standalone_scenarios_that_cannot_run_are_errors(
    candidate: CheckCandidate, message: str
) -> None:
    report = await _checker().run(candidate, [_row(GRAPHS / "sim_stars")], active={})

    assert report.status is CheckRunStatus.ERROR, report
    [scenario] = report.scenarios
    assert scenario.status is ScenarioStatus.ERROR
    assert any(message in failure for failure in scenario.failures), scenario.failures


async def test_each_input_gets_its_own_harness_and_reports_keep_the_suite_order() -> None:
    spec = _json(GRAPHS / "sim_stars" / "graph.yaml")
    interface = spec["interface"]
    assert isinstance(interface, dict)
    interface["inputs"] = {"topic": {"type": "string", "required": False}}
    with_topic: dict[str, JsonValue] = {**S1, "id": "S3", "input": {"topic": "the survey"}}
    candidate = CheckCandidate(
        graph_id="sim_stars",
        kind=GraphKindName.SUBGRAPH,
        base_version=None,
        install_version=1,
        spec=spec,
        scenarios=(S1, with_topic, S2),
    )

    report = await _checker().run(candidate, [], active={})

    assert report.status is CheckRunStatus.PASSED, report
    assert [s.scenario_id for s in report.scenarios] == ["S1", "S3", "S2"]


async def test_a_candidate_that_does_not_load_standalone_is_an_error() -> None:
    """The candidate calls a subgraph version that is not stored: its world cannot load it."""
    spec = _json(GRAPHS / "sim_stars" / "graph.yaml")
    nodes = spec["nodes"]
    assert isinstance(nodes, dict)
    nodes["call"] = {"type": "SUBGRAPH", "graph": "nowhere@1", "edges": {"DONE": "ask_happy"}}
    spec["entry"] = "call"

    report = await _checker().run(_new_stars_spec(spec, (S1,)), [], active={})

    assert report.status is CheckRunStatus.ERROR, report
    [scenario] = report.scenarios
    assert any("did not load in the standalone check world" in f for f in scenario.failures), (
        scenario.failures
    )


def _new_stars_spec(spec: dict[str, JsonValue], scenarios: tuple[JsonValue, ...]) -> CheckCandidate:
    return CheckCandidate(
        graph_id="sim_stars",
        kind=GraphKindName.SUBGRAPH,
        base_version=None,
        install_version=1,
        spec=spec,
        scenarios=scenarios,
    )


def test_standalone_scenarios_validate() -> None:
    assert _checker().validate([S1, S2]) == []
    bad = _checker().validate([{**S1, "input": "not a map"}])
    assert [d.yaml_path for d in bad] == ["scenarios[0].input"]
