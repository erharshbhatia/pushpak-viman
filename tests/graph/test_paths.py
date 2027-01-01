from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from engine.application.builder.generation import GenerationWorld, ScenarioSynthesizer
from engine.application.builder.ports import ScenarioStatus
from engine.domain.coverage import Constraint, CoverageCriterion, EdgeDriver
from engine.domain.values import JsonValue
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.analysis.paths import coverage_inventory, enumerate_paths, plan_paths
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.validation import validate_path
from simulator.explore import explore, local_check
from tests.conftest import DEMO_GRAPHS

pytestmark = pytest.mark.usefixtures("reserve_tenant")


@pytest.mark.parametrize("question", ["ask_rating", "ask_comment"])
async def test_question_timeout_generates_a_clock_advance(
    env: ValidationEnv, question: str
) -> None:
    world = load_coverage_world(DEMO_GRAPHS / "collect_feedback", env)
    spec = world.graph.spec
    interface = spec.interface
    assert interface is not None
    topic = interface.inputs["topic"].model_copy(update={"required": False})
    interface = interface.model_copy(update={"inputs": {**interface.inputs, "topic": topic}})
    world = replace(
        world, graph=replace(world.graph, spec=spec.model_copy(update={"interface": interface}))
    )
    path = next(
        route
        for route in enumerate_paths(world.graph, CoverageCriterion.SIMPLE_PATHS, max_paths=250)
        if any(s.edge.source == question and s.edge.label == "timeout" for s in route.steps)
        and not any(s.driver is EdgeDriver.TOOL_ERROR for s in route.steps)
        and "save_with_account" not in route.nodes
    )
    timeout = next(s for s in path.steps if s.edge.source == question and s.edge.label == "timeout")
    assert timeout.driver is EdgeDriver.PROMPT_EXPIRY
    generation = GenerationWorld(
        world,
        (),
        fixture="one_account_one_due",
        contact={"channel": "CLI", "mobile": "5550100001"},
    )
    case = ScenarioSynthesizer().from_path(path, generation)
    assert case.reason is None
    script = case.scenario["script"]
    assert isinstance(script, list)
    assert any(
        earlier
        == {"expect": {"cursor": f"collect_feedback/{question}", "status": "AWAITING_INPUT"}}
        and later == {"advance": "24h"}
        for earlier, later in pairwise(script)
    )
    scenario: dict[str, JsonValue] = {**case.scenario, "input": {"topic": "timeout test"}}
    report = await local_check(world, [scenario], follow_path=True)
    (result,) = report.scenarios
    assert result.status is ScenarioStatus.PASSED, result.failure
    assert timeout.edge.id in result.edges_taken


def test_stored_graphs_cover_reachable_edges_and_nodes(env: ValidationEnv) -> None:
    graphs = {g.ref: g for report in validate_path(DEMO_GRAPHS, env) if (g := report.graph)}
    assert len(graphs) == 10
    for graph in graphs.values():
        paths = enumerate_paths(graph, max_paths=250, subgraphs=graphs)
        edges, nodes = coverage_inventory(graph, subgraphs=graphs)
        assert {s.edge.id for path in paths for s in path.steps} == edges, graph.id
        assert {n for path in paths for n in path.nodes} == nodes, graph.id


def test_caps_paths_and_enters_pinned_subgraphs(env: ValidationEnv) -> None:
    graphs = {g.ref: g for report in validate_path(DEMO_GRAPHS, env) if (g := report.graph)}
    graph = graphs[GraphRef("renew_reservation", 1)]
    routes = enumerate_paths(
        graph, CoverageCriterion.SIMPLE_PATHS, k=0, max_paths=2, subgraphs=graphs
    )
    assert len(routes) == 2
    assert any(n.startswith("identify_account/") for route in routes for n in route.nodes)
    assert all(len(set(route.nodes)) == len(route.nodes) for route in routes)


@pytest.mark.parametrize("overwrites_counter", [False, True])
async def test_whole_context_return_only_breaks_attribution_for_its_outputs(
    env: ValidationEnv, tmp_path: Path, overwrites_counter: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    root_dir = tmp_path / "return_fields"
    root_dir.mkdir()
    root = root_dir / "graph.yaml"
    root.write_text(
        """
graph: {id: return_fields, version: 1, kind: ROOT, title: Return fields,
        description: Read then call a subgraph, owner: tests}
intents:
  - {id: RETURN_FIELDS, description: Run the return test, examples: {en: [return fields]}}
requires: {assurance: L0, channels: [CLI]}
context:
  counter: {type: engine.Counter, source: COMPUTED}
  unrelated: {type: int, source: COMPUTED}
entry: read
nodes:
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'test'", subject: "'test'"},
                save_as: ctx.counter}
    edges: {next: child, error: other}
  child:
    type: SUBGRAPH
    graph: return_values@1
    save_as: ctx
    edges: {RETURNED: check}
  check:
    type: BRANCH
    edges:
      next: [{when: "ctx.counter.count == 0", to: done}, {to: other}]
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""",
        encoding="utf-8",
    )
    child = tmp_path / "return_values"
    child.mkdir()
    output = "counter: \"{'count': 3}\"" if overwrites_counter else 'unrelated: "1"'
    (child / "graph.yaml").write_text(
        f"""
graph: {{id: return_values, version: 1, kind: SUBGRAPH, title: Return values,
         description: Return a subset of fields, owner: tests}}
interface:
  outcomes: [RETURNED]
  outputs:
    counter: {{type: engine.Counter, required: false}}
    unrelated: {{type: int, required: false}}
entry: done
nodes:
  done:
    type: COMPLETE
    outcome: RETURNED
    output: {{{output}}}
""",
        encoding="utf-8",
    )
    world = load_coverage_world(root, env, graphs_dir=tmp_path)
    route = next(
        path
        for path in enumerate_paths(world.graph, subgraphs=world.subgraphs)
        if path.outcome == "COMPLETED"
    )
    (constraint,) = route.steps[-1].constraints
    if overwrites_counter:
        assert constraint == Constraint("ctx.counter.count", "==", 0)
    else:
        assert constraint == Constraint(
            "ctx.counter.count", "==", 0, "read", "engine.counter.get", "count"
        )
        monkeypatch.setenv("RE_BUILDER__FIXTURE_SYNTHESIZER", "")
        report = await explore(root_dir)
        assert all(finding.path_id != route.id for finding in report.findings), report.findings
        result = next(row for row in report.scenarios if row.scenario_id == f"generated-{route.id}")
        assert result.status == ScenarioStatus.PASSED, result.failures
        assert result.edges_taken == tuple(step.edge.id for step in route.steps)


def test_labelled_edge_cap_reports_truncation(env: ValidationEnv) -> None:
    graphs = {g.ref: g for report in validate_path(DEMO_GRAPHS, env) if (g := report.graph)}
    graph = graphs[GraphRef("renew_reservation", 1)]
    capped, truncated = plan_paths(graph, subgraphs=graphs)
    full, full_truncated = plan_paths(graph, max_paths=250, subgraphs=graphs)
    assert len(capped) == 50
    assert truncated
    assert full[:50] == capped
    assert not full_truncated
    assert any(s.edge.id == "another_one->done_renewed:timeout" for p in full for s in p.steps)
    assert all(
        s.edge.id != "another_one->expired_close:prompt_expiry" for p in full for s in p.steps
    )
    assert (
        "another_one->expired_close:prompt_expiry"
        not in coverage_inventory(graph, subgraphs=graphs)[0]
    )


def test_bounded_routes_only_end_at_sinks(env: ValidationEnv) -> None:
    graphs = {g.ref: g for report in validate_path(DEMO_GRAPHS, env) if (g := report.graph)}
    graph = graphs[GraphRef("renew_reservation", 1)]
    paths = enumerate_paths(graph, k=0, max_paths=250, subgraphs=graphs)
    assert paths
    assert all(graph.node(path.nodes[-1]).spec.IS_SINK for path in paths)


def test_guarded_fixed_choice_buttons_drive_the_selected_branch(env: ValidationEnv) -> None:
    graphs = {g.ref: g for report in validate_path(DEMO_GRAPHS, env) if (g := report.graph)}
    graph = graphs[GraphRef("renew_reservation", 1)]
    paths = enumerate_paths(graph, max_paths=250, subgraphs=graphs)
    choices = {
        (s.edge.target, s.button)
        for path in paths
        for s in path.steps
        if s.edge.source == "retry_choice" and s.edge.label == "next"
    }
    assert choices == {
        ("next_attempt_same", "RETRY"),
        ("next_attempt_change", "CHANGE_CHANNEL"),
        ("done_not_renewed", "STOP"),
    }
