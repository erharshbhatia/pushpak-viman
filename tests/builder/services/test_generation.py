from dataclasses import replace
from pathlib import Path

import pytest

from engine.application.builder.catalog_views import EventSourceInfo, EventStatusInfo
from engine.application.builder.generation import (
    GenerationWorld,
    ScenarioSynthesizer,
    runnable_event_sources,
)
from engine.application.builder.ports import ScenarioStatus
from engine.domain.coverage import Constraint, CoverageCriterion, EdgeDriver
from engine.domain.inbox import EventKind
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.analysis.paths import enumerate_paths
from engine.graph.linter.context import ValidationEnv
from simulator.explore import local_check
from simulator.loader import parse_scenarios
from simulator.spec.scenario import TestSuite
from tests.conftest import DEMO_GRAPHS
from tests.reserve.provider import provider as tenant

pytestmark = pytest.mark.usefixtures("reserve_tenant")

GRAPHS = DEMO_GRAPHS


def _state_examples(env: ValidationEnv) -> GenerationWorld:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    events = tuple(
        EventSourceInfo(
            name=name,
            kind=kind,
            correlation_source="renewal",
            payload_model=None,
            payload_fields=("status",),
            status_field="status",
            statuses=tuple(
                EventStatusInfo(value=status, label=None) for status in tenant.event_statuses[name]
            ),
        )
        for name, kind in (
            ("renewal", EventKind.AUTHORITATIVE),
            ("approval_page", EventKind.HINT),
        )
    )
    return GenerationWorld(
        world,
        events,
        fixture="one_account_one_due",
        contact={"channel": "CLI", "mobile": "5550100001"},
        status_controls=tenant.status_controls(),
    )


@pytest.mark.parametrize(
    ("edge", "reason"),
    [
        ("decide_lock->clear_expired_lock:next", "pre-existing counter state"),
        ("guard_decide->lock_unverified:unknown", "counter state that makes"),
        ("after_failure->tell_locked_now:next", "more counter events"),
        ("another_one->reset_for_next:yes", "new fixture collection"),
        ("route_status->still_processing:PENDING", "past mock expiry"),
        ("check_quote->count_requote:next", "changed value"),
        ("check_request_attempts->handoff:next", "this route sets it to"),
    ],
)
def test_reports_specific_unsupported_state_requirements(
    env: ValidationEnv, edge: str, reason: str
) -> None:
    generation = _state_examples(env)
    world = generation.coverage
    generated = [
        ScenarioSynthesizer().from_path(path, generation)
        for path in enumerate_paths(world.graph, max_paths=250, subgraphs=world.subgraphs)
        if any(step.edge.id == edge for step in path.steps)
    ]
    assert any(case.reason is not None and reason in case.reason for case in generated)
    explained = [
        case.diagnosis.model_dump(mode="json")
        for case in generated
        if case.reason is not None and reason in case.reason and case.diagnosis is not None
    ]
    assert explained
    if reason == "this route sets it to":
        assert any(
            "Conditions on attempt seq conflict" in item["headline"]
            and "this route sets it to" in item["why"]
            for item in explained
        )
    elif reason in {"new fixture collection", "changed value"}:
        for item in explained:
            assert item["category"] == "DATA_CHANGES_MID_RUN"
            node = f"'{item['step']['node_label']}'"
            assert node in item["headline"]
            assert f"Split the run at {node}" in item["fixes"][0]["detail"]
    else:
        assert any(
            name and name in item["headline"]
            for item in explained
            for name in (item["step"]["node_label"], "No fixture provides the required")
        )
    assert all(reason in item["why"] for item in explained)
    assert all("->" not in item["why"] for item in explained)


async def test_generated_status_can_be_observed_after_a_timer_or_a_hint(env: ValidationEnv) -> None:
    generation = _state_examples(env)
    world = generation.coverage
    paths = enumerate_paths(world.graph, max_paths=250, subgraphs=world.subgraphs)
    scenarios = []
    for expected, mode in (
        ("route_status->confirmed_by_status:APPROVED", "settle"),
        ("route_after_hint->confirmed_by_status:APPROVED", "settled_hint"),
    ):
        script = next(
            case.scenario
            for path in paths
            if any(step.edge.id == expected for step in path.steps)
            if (case := ScenarioSynthesizer().from_path(path, generation)).reason is None
            and not case.needs_model
        )
        entries = script["script"]
        assert isinstance(entries, list)
        assert any(
            isinstance(entry, dict)
            and isinstance(event := entry.get("event"), dict)
            and event.get("mode") == mode
            for entry in entries
        )
        scenarios.append(dict(script))
    report = await local_check(world, scenarios, follow_path=True)
    assert [s.status for s in report.scenarios] == [ScenarioStatus.PASSED] * 2, report


async def test_generated_follow_up_timer_drives_the_second_poll(env: ValidationEnv) -> None:
    generation = _state_examples(env)
    world = generation.coverage
    spec = world.graph.spec
    world = replace(
        world,
        graph=replace(
            world.graph,
            spec=spec.model_copy(update={"params": {**spec.params, "approval_wait": "1m"}}),
        ),
    )
    generation = replace(generation, coverage=world)
    paths = enumerate_paths(world.graph, max_paths=250, subgraphs=world.subgraphs)
    approved = next(
        path
        for path in paths
        if any(step.edge.id == "route_status->confirmed_by_status:APPROVED" for step in path.steps)
        and (case := ScenarioSynthesizer().from_path(path, generation)).reason is None
        and not case.needs_model
    )
    pending_loop = (
        "route_status->still_processing:PENDING",
        "still_processing->tell_processing:next",
        "tell_processing->count_poll:next",
        "count_poll->wait_then_poll:next",
        "wait_then_poll->status_check:next",
        "status_check->route_status:next",
    )
    steps = {step.edge.id: step for path in paths for step in path.steps}
    poll = next(i for i, step in enumerate(approved.steps) if step.edge.source == "route_status")
    route = (
        *approved.steps[:poll],
        *(steps[edge] for edge in pending_loop),
        *approved.steps[poll:],
    )
    case = ScenarioSynthesizer().from_path(
        replace(
            approved, steps=route, nodes=(*[step.edge.source for step in route], approved.nodes[-1])
        ),
        generation,
    )

    assert case.reason is None
    report = await local_check(world, [dict(case.scenario)], follow_path=True)
    assert [s.status for s in report.scenarios] == [ScenarioStatus.PASSED], report


def test_builds_simulator_actions_for_existing_workflow_drivers(env: ValidationEnv) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    event = EventSourceInfo(
        name="renewal",
        kind=EventKind.AUTHORITATIVE,
        correlation_source="renewal",
        payload_model=None,
        payload_fields=(),
        status_field="status",
        statuses=(EventStatusInfo(value="APPROVED", label=None),),
    )
    synthesizer = ScenarioSynthesizer()
    seen: set[str] = set()
    for path in enumerate_paths(world.graph, subgraphs=world.subgraphs):
        generated = synthesizer.from_path(path, GenerationWorld(world, (event,)))
        assert isinstance(parse_scenarios([dict(generated.scenario)], file="generated"), TestSuite)
        script = generated.scenario["script"]
        assert isinstance(script, list)
        assert script[0] is not None
        seen.update(key for entry in script if isinstance(entry, dict) for key in entry)
        if any(step.driver is EdgeDriver.MODEL for step in path.steps):
            assert generated.needs_model
        if any(
            isinstance(entry, dict)
            and entry.get("user") in ("What is the status?", "100", "Test input")
            for entry in script
        ):
            assert generated.needs_model
    assert {"user", "expect", "advance", "event", "fault"} <= seen


def test_rejects_opaque_and_contradictory_constraints(env: ValidationEnv) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    path = enumerate_paths(world.graph, max_paths=1, subgraphs=world.subgraphs)[0]
    for constraints, expected in (
        ((Constraint("unknown()", "OPAQUE"),), "cannot be translated"),
        ((Constraint("ctx.value", ">=", 2), Constraint("ctx.value", "<", 2)), "disagree"),
    ):
        path = replace(path, steps=(replace(path.steps[0], constraints=constraints),))
        generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
        assert generated.reason is not None
        assert expected in generated.reason
        assert generated.diagnosis is not None
        diagnosis = generated.diagnosis.model_dump(mode="json")
        edge = path.steps[0].edge.id
        assert diagnosis["step"]["expected_edge"] == edge
        if expected == "disagree":
            assert "Conditions on value conflict at '" in diagnosis["headline"]
            assert "is at least 2 on '" in diagnosis["why"]
            assert "is less than 2 on '" in diagnosis["why"]
            assert diagnosis["fixes"][0]["target"]["check"] == "ctx.value"
        else:
            assert "No scripted driver for '" in diagnosis["headline"]
        assert edge not in diagnosis["headline"]
        assert edge not in diagnosis["why"]


async def test_repeated_read_of_the_due_list_after_a_write_can_follow_the_route(
    env: ValidationEnv,
) -> None:
    generation = _state_examples(env)
    world = generation.coverage
    path = next(
        path
        for path in enumerate_paths(world.graph, subgraphs=world.subgraphs, max_paths=250)
        if path.id == "db62569602d13d114b44"
    )
    writer = "find_due"
    count_checks = [
        (index, step, constraint)
        for index, step in enumerate(path.steps)
        for constraint in step.constraints
        if constraint.writer_node == writer and constraint.operator == "size=="
    ]
    (first, _, one), (second, other, zero) = count_checks
    assert (one.value, zero.value) == (1, 0)
    assert any(step.edge.source == writer for step in path.steps[first + 1 : second])
    synthesizer = ScenarioSynthesizer()
    baseline = synthesizer.from_path(path, generation)
    assert baseline.diagnosis is None
    assert one in baseline.constraints
    assert zero not in baseline.constraints
    metadata = baseline.scenario["generated"]
    assert isinstance(metadata, dict)
    assert metadata["data_change_edges"] == [second]
    report = await local_check(world, [dict(baseline.scenario)], follow_path=True)
    (checked,) = report.scenarios
    assert checked.status == ScenarioStatus.PASSED, checked.failures
    assert checked.edges_taken == tuple(item.edge.id for item in path.steps)

    start, read = path.steps[first - 1], path.steps[second - 1]
    no_write = synthesizer.from_path(
        replace(path, steps=(start, path.steps[first], read, other)),
        GenerationWorld(world),
    )
    assert no_write.diagnosis is not None
    mid_run = no_write.diagnosis.model_dump(mode="json")
    assert mid_run["category"] == "DATA_CHANGES_MID_RUN"
    assert mid_run["blame"] == "TEST_DATA"
    assert mid_run["headline"] == "'Find due' needs different fixture data mid-run."
    assert "earlier read, 'Find due' finds exactly 1 record" in mid_run["why"]
    assert "later read, 'Find due' finds no records" in mid_run["why"]
    assert "->" not in mid_run["why"]
    split, change = mid_run["fixes"]
    assert split["title"] == "Split the test"
    assert "Split the run at 'Find due' and give each test a separate fixture." in split["detail"]
    assert change["title"] == "Change the test data mid-run"
    assert "before the later read at 'Find due'" in change["detail"]
    assert "Mid-run fixture swaps are not supported yet." in change["detail"]

    steps = (*path.steps[: first + 1], other)
    result = synthesizer.from_path(replace(path, steps=steps), GenerationWorld(world))
    assert result.diagnosis is not None
    diagnosis = result.diagnosis.model_dump(mode="json")
    assert diagnosis["category"] == "CONTRADICTORY_CONDITIONS"
    assert diagnosis["blame"] == "WORKFLOW"
    assert "finds exactly 1 record on 'Route by count' to 'Pick single' (Next)" in diagnosis["why"]
    assert "finds no records on 'Route by count' to 'Offer new' (Next)" in diagnosis["why"]


@pytest.mark.parametrize(
    ("write_namespace", "write_exit", "read_subject"),
    [
        ("first", "confirmed", "'test'"),
        ("different", "confirmed", "'test'"),
        ("first", "failed", "'test'"),
        ("first", "unknown", "'test'"),
        ("first", "failed", "params.subject"),
    ],
)
async def test_repeated_read_after_counter_write(
    env: ValidationEnv, tmp_path: Path, write_namespace: str, write_exit: str, read_subject: str
) -> None:
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: counter_change, version: 1, kind: ROOT, title: Counter change,
        description: Read the counter after a write, owner: tests}
intents:
  - {id: COUNTER_CHANGE, description: Run the counter test, examples: {en: [counter change]}}
requires: {assurance: L0, channels: [CLI]}
params: {subject: test}
context:
  counter: {type: engine.Counter, source: COMPUTED}
  incremented: {type: engine.Counter, source: COMPUTED}
entry: read
nodes:
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'first'", subject: "READ_SUBJECT"},
                save_as: ctx.counter}
    edges: {next: route, error: other}
  route:
    type: BRANCH
    title: Check count
    edges:
      next:
        - {when: "ctx.counter.count == 0", to: increment}
        - {when: "ctx.counter.count != 0", to: done}
        - {to: other}
  increment:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'WRITE_NAMESPACE'", subject: "'test'", event_ref: "'one'", window: "duration('1h')"}
    idempotency_key: "'counter-change'"
    save_as: ctx.incremented
    edges: {confirmed: read, failed: read, unknown: read}
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""".replace("WRITE_NAMESPACE", write_namespace).replace("READ_SUBJECT", read_subject),
        encoding="utf-8",
    )
    world = load_coverage_world(graph, env)
    path = next(
        path
        for path in enumerate_paths(world.graph, CoverageCriterion.SIMPLE_PATHS)
        if path.outcome == "COMPLETED"
        and [item.edge.label for item in path.steps if item.edge.source == "increment"]
        == [write_exit]
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (checked,) = report.scenarios
    if write_exit != "confirmed":
        assert checked.status == ScenarioStatus.FAILED
        assert checked.edges_taken != tuple(item.edge.id for item in path.steps)
        diagnosis = generated.diagnosis
        assert diagnosis is not None
        assert diagnosis.category == "DATA_CHANGES_MID_RUN"
        assert diagnosis.blame == "TEST_DATA"
        assert "One fixed fixture cannot meet both" in diagnosis.why
        metadata = generated.scenario["generated"]
        assert isinstance(metadata, dict)
        assert "data_change_edges" not in metadata
        return
    assert generated.diagnosis is None, generated.diagnosis
    assert generated.constraints == ()
    if write_namespace == "first":
        assert checked.status == ScenarioStatus.PASSED, checked.failures
        assert checked.edges_taken == tuple(item.edge.id for item in path.steps)
        return
    assert checked.status == ScenarioStatus.FAILED
    diagnosis = checked.diagnosis
    assert diagnosis is not None
    assert diagnosis.category == "ROUTE_DIVERGED"
    assert "'Check count'" in diagnosis.headline
    assert "The data did not change as the route needed after the earlier write." in diagnosis.why
    assert "The last recorded value of counter count was 0" in diagnosis.why


async def test_retry_reads_a_different_counter_after_a_failed_write(
    env: ValidationEnv, tmp_path: Path
) -> None:
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: counter_recovery, version: 1, kind: ROOT, title: Counter recovery,
        description: Check a different subject after failure, owner: tests}
intents:
  - {id: COUNTER_RECOVERY, description: Check recovery, examples: {en: [check recovery]}}
requires: {assurance: L0, channels: [CLI]}
context:
  subject: {type: string, source: COMPUTED}
  counter: {type: engine.Counter, source: COMPUTED}
  write_result: {type: engine.Counter, source: COMPUTED}
entry: seed
nodes:
  seed:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'recovery'", subject: "'primary'", event_ref: "'seed'", window: "duration('1h')"}
    idempotency_key: "'seed'"
    save_as: ctx.write_result
    edges: {confirmed: primary, failed: other, unknown: other}
  primary:
    type: SET
    set: {ctx.subject: "'primary'"}
    edges: {next: read}
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'recovery'", subject: ctx.subject},
                save_as: ctx.counter}
    edges: {next: route, error: other}
  route:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.counter.count != 0", to: write}
        - {when: "ctx.counter.count == 0", to: done}
        - {to: other}
  write:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'recovery'", subject: ctx.subject, event_ref: "'write'", window: "duration('1h')"}
    idempotency_key: "'write'"
    save_as: ctx.write_result
    edges: {confirmed: other, failed: fallback, unknown: other}
  fallback:
    type: SET
    set: {ctx.subject: "'fallback'"}
    edges: {next: read}
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""",
        encoding="utf-8",
    )
    world = load_coverage_world(graph, env)
    path = next(
        path
        for path in enumerate_paths(world.graph, CoverageCriterion.SIMPLE_PATHS)
        if path.outcome == "COMPLETED" and "fallback" in path.nodes
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (result,) = report.scenarios
    assert result.status == ScenarioStatus.PASSED, result.failures
    assert result.edges_taken == tuple(item.edge.id for item in path.steps)
    assert generated.diagnosis is None, generated.diagnosis
    metadata = generated.scenario["generated"]
    assert isinstance(metadata, dict)
    assert "data_change_edges" not in metadata


@pytest.mark.parametrize(
    ("subject", "initial_wait", "advance", "second_advance", "passes"),
    [
        ("string(now)", None, "1s", None, True),
        ("string(now)", None, None, None, False),
        ("'fixed'", None, "1m", None, False),
        ("string(is_fresh(ctx.marker))", None, "10s", None, False),
        ("string(is_fresh(ctx.marker))", None, "30s", None, False),
        ("string(is_fresh(ctx.marker))", None, "31s", None, True),
        ("string(is_fresh(ctx.marker))", "30s", "1s", None, True),
        ("string(is_fresh(ctx.marker))", "clear_sibling", "20s", None, True),
        ("string(is_fresh(ctx.marker))", None, "1m", None, True),
        ("string(is_fresh(ctx.marker))", None, "20s", "20s", True),
        ("string(is_fresh(ctx.marker))", None, "20s", "clear_sibling", True),
        ("string(is_fresh(ctx.marker))", None, "subgraph", None, False),
        ("string(has(ctx.marker.count))", None, "clear_opaque_count", None, True),
        ("string(has(ctx.marker.count))", None, "clear_opaque_sibling", None, False),
    ],
)
async def test_repeated_read_with_a_clock_dependent_subject(
    env: ValidationEnv,
    tmp_path: Path,
    subject: str,
    initial_wait: str | None,
    advance: str | None,
    second_advance: str | None,
    passes: bool,
) -> None:
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: clock_counter, version: 1, kind: ROOT, title: Clock counter,
        description: Read a clock-dependent counter, owner: tests}
intents:
  - {id: CLOCK_COUNTER, description: Read the counter, examples: {en: [check counter]}}
requires: {assurance: L0, channels: [CLI]}
context:
  counter: {type: engine.Counter, source: COMPUTED}
  seeded: {type: engine.Counter, source: COMPUTED}
  marker: {type: MARKER_TYPE, source: COMPUTED, freshness: 30s}
  unrelated: {type: int, source: COMPUTED}
types:
  Marker: {fields: {sibling: {type: int, required: false}, value: {type: string}}}
entry: set_marker
nodes:
  set_marker:
    MARKER_PRODUCER
INITIAL_WAIT
  seed:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'clock'", subject: "SUBJECT", event_ref: "'seed'", window: "duration('1h')"}
    idempotency_key: "'seed'"
    save_as: ctx.seeded
    edges: {confirmed: read, failed: other, unknown: other}
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'clock'", subject: "SUBJECT"},
                save_as: ctx.counter}
    edges: {next: route, error: other}
  route:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.counter.count != 0", to: between}
        - {when: "ctx.counter.count == 0", to: done}
        - {to: other}
  between:
    BETWEEN
    edges: {WAIT_EXIT: AFTER_WAIT}
EXTRA_WAIT
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""".replace("SUBJECT", subject)
        .replace(
            "MARKER_TYPE",
            "engine.Counter" if advance and advance.startswith("clear_opaque") else "local.Marker",
        )
        .replace(
            "MARKER_PRODUCER",
            """type: FETCH
    calls:
      marker: {tool: engine.counter.get, input: {namespace: "'marker'", subject: "'marker'"},
               save_as: ctx.marker}
    edges: {next: BEFORE_SEED, error: other}"""
            if advance and advance.startswith("clear_opaque")
            else """type: SET
    set: {ctx.marker: "{'sibling': 1, 'value': 'fresh'}"}
    edges: {next: BEFORE_SEED}""",
        )
        .replace(
            "BETWEEN",
            "type: SUBGRAPH\n    graph: argument_helper@1\n    save_as: ctx"
            if advance == "subgraph"
            else "type: SET\n    set: {ctx.marker.count: UNKNOWN}"
            if advance == "clear_opaque_count"
            else "type: SET\n    set: {ctx.marker.last_event_at: UNKNOWN}"
            if advance == "clear_opaque_sibling"
            else f"type: WAIT_TIMER\n    duration: {advance}"
            if advance is not None
            else "type: SET\n    set: {ctx.marker.value: \"'unchanged clock'\"}",
        )
        .replace("BEFORE_SEED", "initial_wait" if initial_wait else "seed")
        .replace(
            "INITIAL_WAIT",
            """  initial_wait: {type: WAIT_TIMER, duration: 20s, edges: {next: clear_marker}}
  clear_marker: {type: SET, set: {ctx.marker.sibling: ctx.unrelated}, edges: {next: seed}}"""
            if initial_wait == "clear_sibling"
            else f"  initial_wait: {{type: WAIT_TIMER, duration: {initial_wait}, edges: {{next: seed}}}}"
            if initial_wait
            else "",
        )
        .replace("WAIT_EXIT", "RETURNED" if advance == "subgraph" else "next")
        .replace("AFTER_WAIT", "second_wait" if second_advance else "read")
        .replace(
            "EXTRA_WAIT",
            """  second_wait: {type: SET, set: {ctx.marker.sibling: ctx.unrelated}, edges: {next: after_clear}}
  after_clear: {type: WAIT_TIMER, duration: 20s, edges: {next: read}}"""
            if second_advance == "clear_sibling"
            else f"  second_wait: {{type: WAIT_TIMER, duration: {second_advance}, edges: {{next: read}}}}"
            if second_advance
            else "",
        ),
        encoding="utf-8",
    )
    if advance == "subgraph":
        child = tmp_path / "argument_helper"
        child.mkdir()
        (child / "graph.yaml").write_text(
            """
graph: {id: argument_helper, version: 1, kind: SUBGRAPH, title: Argument helper,
        description: Return without replacing the marker, owner: tests}
interface:
  outcomes: [RETURNED]
  outputs: {unrelated: {type: int}}
entry: finish
nodes:
  finish: {type: COMPLETE, outcome: RETURNED, output: {unrelated: "1"}}
""",
            encoding="utf-8",
        )
    world = load_coverage_world(graph, env, graphs_dir=tmp_path)
    path = next(
        path
        for path in enumerate_paths(
            world.graph, CoverageCriterion.SIMPLE_PATHS, subgraphs=world.subgraphs
        )
        if path.outcome == "COMPLETED" and "between" in path.nodes
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (checked,) = report.scenarios
    assert (checked.status == ScenarioStatus.PASSED) == passes, checked.failures
    assert (checked.edges_taken == tuple(item.edge.id for item in path.steps)) == passes
    if passes:
        assert generated.diagnosis is None, generated.diagnosis
    else:
        assert generated.diagnosis is not None
        assert generated.diagnosis.category == "DATA_CHANGES_MID_RUN"
    metadata = generated.scenario["generated"]
    assert isinstance(metadata, dict)
    assert "data_change_edges" not in metadata


@pytest.mark.parametrize(
    ("first", "later", "wait", "passes"),
    [
        ("'seeded'", "'seeded'", "1s", False),
        ("'seeded'", "params.subject", None, False),
        ("'seeded'", "'empty'", None, True),
        ("ctx.source", "ctx.source", "10s", False),
        ("ctx.source", "ctx.other", "10s", True),
    ],
)
async def test_repeated_read_with_a_subgraph_binding(
    env: ValidationEnv, tmp_path: Path, first: str, later: str, wait: str | None, passes: bool
) -> None:
    child = tmp_path / "binding_reader"
    child.mkdir()
    (child / "graph.yaml").write_text(
        """
graph: {id: binding_reader, version: 1, kind: SUBGRAPH, title: Binding reader,
        description: Read a counter using a bound subject, owner: tests}
interface:
  inputs: {subject: {type: string}}
  outcomes: [NONZERO, ZERO, OTHER]
context:
  counter: {type: engine.Counter, source: COMPUTED}
entry: read
nodes:
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'binding'", subject: input.subject},
                save_as: ctx.counter}
    edges: {next: route, error: other}
  route:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.counter.count != 0", to: nonzero}
        - {when: "ctx.counter.count == 0", to: zero}
        - {to: other}
  nonzero: {type: COMPLETE, outcome: NONZERO}
  zero: {type: COMPLETE, outcome: ZERO}
  other: {type: COMPLETE, outcome: OTHER}
""",
        encoding="utf-8",
    )
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: binding_root, version: 1, kind: ROOT, title: Binding root,
        description: Bind subjects for successive reads, owner: tests}
intents:
  - {id: BINDING_ROOT, description: Read the counter, examples: {en: [check counter]}}
requires: {assurance: L0, channels: [CLI]}
params: {subject: seeded}
context:
  source: {type: string, source: COMPUTED, freshness: 30s}
  subject: {type: string, source: COMPUTED, freshness: 30s}
  other: {type: string, source: COMPUTED, freshness: 30s}
  seeded: {type: engine.Counter, source: COMPUTED}
entry: setup
nodes:
  setup:
    type: SET
    set: {ctx.source: "'seeded'", ctx.other: "'empty'"}
    edges: {next: seed}
  seed:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'binding'", subject: "'seeded'", event_ref: "'seed'", window: "duration('1h')"}
    idempotency_key: "'seed'"
    save_as: ctx.seeded
    edges: {confirmed: first, failed: other, unknown: other}
  first:
    type: SUBGRAPH
    graph: binding_reader@1
    input: {subject: "FIRST_SUBJECT"}
    edges: {NONZERO: AFTER_FIRST, ZERO: other, OTHER: other}
WAIT
  later:
    type: SUBGRAPH
    graph: binding_reader@1
    input: {subject: "LATER_SUBJECT"}
    edges: {NONZERO: other, ZERO: done, OTHER: other}
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""".replace("FIRST_SUBJECT", first)
        .replace("LATER_SUBJECT", later)
        .replace("AFTER_FIRST", "wait" if wait else "later")
        .replace(
            "WAIT\n",
            f"  wait: {{type: WAIT_TIMER, duration: {wait}, edges: {{next: later}}}}\n"
            if wait
            else "",
        ),
        encoding="utf-8",
    )
    world = load_coverage_world(graph, env, graphs_dir=tmp_path)
    path = next(
        path
        for path in enumerate_paths(
            world.graph, CoverageCriterion.SIMPLE_PATHS, subgraphs=world.subgraphs
        )
        if path.outcome == "COMPLETED"
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (checked,) = report.scenarios
    assert (checked.status == ScenarioStatus.PASSED) == passes, checked.failures
    assert (checked.edges_taken == tuple(item.edge.id for item in path.steps)) == passes
    assert (generated.diagnosis.category if generated.diagnosis else None) == (
        None if passes else "DATA_CHANGES_MID_RUN"
    )


async def test_set_breaks_read_attribution_on_a_reachable_route(
    env: ValidationEnv, tmp_path: Path
) -> None:
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: counter_override, version: 1, kind: ROOT, title: Counter override,
        description: Override the counter, owner: tests}
intents:
  - {id: COUNTER_OVERRIDE, description: Run the counter test, examples: {en: [counter override]}}
requires: {assurance: L0, channels: [CLI]}
context:
  counter: {type: engine.Counter, source: COMPUTED}
entry: read
nodes:
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'override'", subject: "'test'"},
                save_as: ctx.counter}
    edges: {next: before, error: other}
  before:
    type: BRANCH
    edges:
      next: [{when: "ctx.counter.count == 0", to: override}, {to: other}]
  override:
    type: SET
    set: {ctx.counter.count: "1"}
    edges: {next: after}
  after:
    type: BRANCH
    edges:
      next: [{when: "ctx.counter.count == 1", to: opaque}, {to: other}]
  opaque:
    type: BRANCH
    title: Either allowed count
    edges:
      next: [{when: "ctx.counter.count == 1 || ctx.counter.count == 0", to: done}, {to: other}]
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""",
        encoding="utf-8",
    )
    world = load_coverage_world(graph, env)
    path = next(path for path in enumerate_paths(world.graph) if path.outcome == "COMPLETED")
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (result,) = report.scenarios
    assert result.status == ScenarioStatus.PASSED, result.failures
    assert "override->after:next" in result.edges_taken
    assert generated.diagnosis is not None
    diagnosis = generated.diagnosis.model_dump(mode="json")
    assert diagnosis["category"] == "NO_DRIVER"
    assert diagnosis["blame"] == "TEST"
    assert "'Either allowed count' cannot be translated" in diagnosis["why"]
    assert all(fix["action"] != "EDIT_WORKFLOW" for fix in diagnosis["fixes"])
    assert generated.constraints == ()


def test_handoff_diagnosis_starts_with_a_sentence(env: ValidationEnv) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    path = next(
        path
        for path in enumerate_paths(world.graph, subgraphs=world.subgraphs, max_paths=250)
        if path.id == "3c1223a6950c6fc98afb"
    )
    result = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    assert result.diagnosis is not None
    assert result.diagnosis.why == "Releasing 'Handoff' requires a human agent."


async def test_generated_renew_reservation_button_and_event_pass_with_packaged_fixture(
    env: ValidationEnv,
) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    event = EventSourceInfo(
        name="renewal",
        kind=EventKind.AUTHORITATIVE,
        correlation_source="renewal",
        payload_model=None,
        payload_fields=(),
        status_field="status",
        statuses=(EventStatusInfo(value="APPROVED", label=None),),
    )
    generation = GenerationWorld(
        world,
        (event,),
        fixture="one_account_one_due",
        contact={"channel": "CLI", "mobile": "5550100001"},
    )
    paths = enumerate_paths(world.graph, max_paths=250, subgraphs=world.subgraphs)
    button = next(
        p
        for p in paths
        if p.steps[2].edge.id == "identify_account/confirm_one->identify_account/ask_id:no"
        and p.outcome == "EXPIRED"
        and len(p.steps) == 5
    )
    approved = next(
        p
        for p in paths
        if p.outcome == "RENEWED"
        and p.steps[-1].edge.id == "another_one->done_renewed:timeout"
        and any(s.driver is EdgeDriver.EVENT and s.source == event.name for s in p.steps)
        and not any(s.driver is EdgeDriver.TOOL_ERROR for s in p.steps)
    )
    scenarios = []
    for path in (button, approved):
        scenario = ScenarioSynthesizer().from_path(path, generation)
        assert scenario.reason is None
        assert not scenario.needs_model
        scenarios.append(dict(scenario.scenario))
    report = await local_check(world, scenarios, follow_path=True)
    assert [scenario.status for scenario in report.scenarios] == [ScenarioStatus.PASSED] * 2, report
    assert len(set().union(*(s.edges_taken for s in report.scenarios))) > 30


def test_callback_default_is_undrivable_when_mock_cannot_send_that_status(
    env: ValidationEnv,
) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    source = EventSourceInfo(
        name="renewal",
        kind=EventKind.AUTHORITATIVE,
        correlation_source="renewal",
        payload_model=None,
        payload_fields=(),
        status_field="status",
        statuses=tuple(
            EventStatusInfo(value=status, label=None)
            for status in ("APPROVED", "REJECTED", "EXPIRED", "WITHDRAWN", "PENDING")
        ),
    )
    path = next(
        path
        for path in enumerate_paths(world.graph, subgraphs=world.subgraphs, max_paths=250)
        if any(step.edge.id == "route_callback->status_check:default" for step in path.steps)
    )
    events = runnable_event_sources(
        (source,), {"renewal": ("APPROVED", "REJECTED", "EXPIRED", "WITHDRAWN")}
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world, events))
    assert generated.reason == "no event status satisfies the route after 'Await approval'."


async def test_generated_guarded_choice_and_scoped_builtin_fault_pass(
    env: ValidationEnv,
) -> None:
    world = load_coverage_world(GRAPHS / "renew_reservation", env)
    event = EventSourceInfo(
        name="renewal",
        kind=EventKind.AUTHORITATIVE,
        correlation_source="renewal",
        payload_model=None,
        payload_fields=(),
        status_field="status",
        statuses=(EventStatusInfo(value="REJECTED", label=None),),
    )
    generation = GenerationWorld(
        world,
        (event,),
        fixture="one_account_one_due",
        contact={"channel": "CLI", "mobile": "5550100001"},
    )
    paths = enumerate_paths(world.graph, max_paths=250, subgraphs=world.subgraphs)
    scenarios = []
    expected_edges = (
        "check_lock->lock_unverified:error",
        "retry_choice->done_not_renewed:next",
    )
    for edge in expected_edges:
        path = next(p for p in paths if edge in [step.edge.id for step in p.steps])
        generated = ScenarioSynthesizer().from_path(path, generation)
        assert generated.reason is None
        scenarios.append(dict(generated.scenario))
    report = await local_check(world, scenarios, follow_path=True)
    assert [scenario.status for scenario in report.scenarios] == [ScenarioStatus.PASSED] * 2, report
    assert all(
        edge in scenario.edges_taken
        for edge, scenario in zip(expected_edges, report.scenarios, strict=True)
    )
