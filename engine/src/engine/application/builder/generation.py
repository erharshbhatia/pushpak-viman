"""Turn an edge plan into an ordinary simulator scenario, without importing the simulator."""

import re
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from operator import ge, gt, le, lt
from typing import Protocol, runtime_checkable

from engine.application.builder.argument_provenance import ArgumentProvenance, RouteTime
from engine.application.builder.catalog_views import EventSourceInfo
from engine.application.builder.coverage import CoverageWorld
from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    DiagnosisRoute,
    DiagnosisStep,
    diagnose,
    field_name,
    graph_node_names,
    name_references,
    node_name,
    tool_name,
)
from engine.application.builder.route_state import COUNTER_TOOLS, state_problem
from engine.conversation.payloads import intent_payload
from engine.domain.coverage import (
    Constraint,
    CoverageCriterion,
    CoveragePath,
    EdgeDriver,
    PathStep,
    Scalar,
)
from engine.domain.values import JsonValue
from engine.expr.functions import DURATION_LITERAL, parse_duration
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.base import ToolAccess
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.fetch import FetchSpec
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.graph.spec.nodes.wait_event import WaitEventSpec
from engine.graph.spec.nodes.wait_timer import WaitTimerSpec

_CTX_PATH = re.compile(r"ctx\.[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*")
FIRST_OFFERED = "@first-offered"


@dataclass(frozen=True, slots=True)
class StatusControl:
    source: str
    hint: str
    read_tool: str
    read_field: str
    settle_statuses: frozenset[str]
    pending_status: str
    expires_after_seconds: int
    collection_changes: tuple[tuple[str, str], ...] = ()
    snapshot_reads: frozenset[str] = frozenset()


@runtime_checkable
class ScenarioStatusSupport(Protocol):
    def status_controls(self) -> tuple[StatusControl, ...]: ...


def runnable_event_sources(
    sources: tuple[EventSourceInfo, ...], supported: Mapping[str, Sequence[str]]
) -> tuple[EventSourceInfo, ...]:
    return tuple(
        replace(
            source,
            statuses=tuple(
                status for status in source.statuses if status.value in supported[source.name]
            ),
        )
        for source in sources
        if source.name in supported
    )


@dataclass(frozen=True, slots=True)
class GenerationWorld:
    coverage: CoverageWorld
    events: tuple[EventSourceInfo, ...] = ()
    contact: Mapping[str, JsonValue] | None = None
    fixture: JsonValue = None
    model_utterance: str | None = None
    status_controls: tuple[StatusControl, ...] = ()


@dataclass(frozen=True, slots=True)
class GeneratedScenario:
    scenario: Mapping[str, JsonValue]
    constraints: tuple[Constraint, ...] = ()
    reason: str | None = None
    needs_model: bool = False
    diagnosis: Diagnosis | None = None


class ScenarioSynthesizer:
    def from_path(self, path: CoveragePath, world: GenerationWorld) -> GeneratedScenario:
        script: list[JsonValue] = []
        base: dict[str, JsonValue] = {
            "id": _scenario_id(path),
            "title": _title(path),
            "script": script,
            "generated": {
                "path_id": path.id,
                "criterion": path.criterion.value,
                "edges": [item.edge.id for item in path.steps],
            },
        }
        if world.fixture is not None:
            base["fixture"] = world.fixture
        if world.contact is not None:
            base["contact"] = dict(world.contact)
        root = world.coverage.graph
        planned = tuple(item.edge.id for item in path.steps)
        names = graph_node_names(root, world.coverage.subgraphs.get)

        def problem(
            category: DiagnosisCategory,
            reason: str,
            item: PathStep | None,
            field: str | None = None,
        ) -> Diagnosis:
            graph, node_id = _frame(world.coverage, item.edge.source) if item else (None, "")
            node = graph.nodes.get(node_id) if graph is not None else None
            return diagnose(
                category,
                why=name_references(reason, names, edges=planned, nodes=path.nodes),
                step=DiagnosisStep(
                    node=item.edge.source if item else None,
                    node_label=node.spec.title if node else None,
                    expected_edge=item.edge.id if item else None,
                ),
                route=DiagnosisRoute(planned=planned, taken=(), diverged_at=None),
                target_detail=field,
                subject=path.intent or root.spec.graph.title or node_name(root.id, {}),
                names=names,
            )

        if root.is_root:
            if path.intent is None:
                return GeneratedScenario(
                    base,
                    reason="the root graph does not declare a start intent",
                    diagnosis=problem(
                        DiagnosisCategory.NO_DRIVER,
                        "the root graph does not declare a start intent",
                        None,
                    ),
                )
            script.append({"user": {"button": intent_payload(path.intent)}})
        else:
            base["input"] = {}
            required = [
                name
                for name, spec in (
                    root.spec.interface.inputs.items() if root.spec.interface else ()
                )
                if spec.required
            ]
            if required:
                missing_inputs = f"the subgraph requires input values: {', '.join(required)}"
                return GeneratedScenario(
                    base,
                    reason=missing_inputs,
                    diagnosis=problem(DiagnosisCategory.NO_DRIVER, missing_inputs, None),
                )

        tool_calls: Counter[str] = Counter()
        groups, opaque = _constraint_groups(path)
        constraint_problem = _constraint_problem(path, groups, opaque)
        issue = problem(*constraint_problem) if constraint_problem else None
        needs_model = False
        model_item = None
        previous: list[tuple[PathStep, CompiledNode]] = []
        writes: list[int] = []
        timeline = [RouteTime(turn=-1 if root.is_root else None)]
        mutations: dict[str, int] = {}
        snapshot_reads = frozenset().union(
            *(control.snapshot_reads for control in world.status_controls)
        )
        for index, item in enumerate(path.steps):
            time = timeline[-1]
            graph, node_id = _frame(world.coverage, item.edge.source)
            node = graph.nodes.get(node_id) if graph is not None else None
            if node is None or graph is None:
                issue = issue or problem(
                    DiagnosisCategory.NO_DRIVER,
                    f"the node {item.edge.source} cannot be resolved",
                    item,
                )
                continue
            if issue is None:
                collection = _collection_problem(item, previous, mutations)
                state = state_problem(item, node, graph, previous, snapshot_reads)
                if state:
                    constraint_category, constraint_reason, constraint_field = state
                    issue = problem(constraint_category, constraint_reason, item, constraint_field)
                elif collection:
                    issue = problem(DiagnosisCategory.DATA_CHANGES_MID_RUN, collection, item)
            if item.driver is EdgeDriver.TOOL_ERROR:
                if item.tool is None:
                    issue = issue or problem(
                        DiagnosisCategory.NO_DRIVER,
                        f"there is no fault target at {item.edge.source}",
                        item,
                    )
                else:
                    kind = item.edge.label
                    before = _last_action(script)
                    if before is None:
                        issue = issue or problem(
                            DiagnosisCategory.NO_DRIVER,
                            "a fault cannot be injected before a standalone start",
                            item,
                        )
                    else:
                        script.insert(
                            before,
                            {"fault": {"tool": item.tool, "kind": kind, "node": node.id}},
                        )
            action, unsupported, model = _action(
                item, node, root, world, path.steps[index + 1 :], previous
            )
            setup, state_reason = _status_action(
                item, node, action, world, path.steps[index + 1 :], previous
            )
            needs_model = needs_model or model
            if model and model_item is None:
                model_item = item
            if issue is None and (unavailable := unsupported or state_reason):
                issue = problem(DiagnosisCategory.NO_DRIVER, unavailable, item)
            if action is not None:
                if node.spec.ASKS_QUESTION or node.spec.IS_WAIT:
                    cursor = item.edge.source if root.is_root else f"{root.id}/{item.edge.source}"
                    script.append(_expect_wait(cursor, node))
                if setup is not None:
                    script.append(setup)
                script.append(action)
                for candidate in (setup, action):
                    time = time.after(candidate, index)
                    for tool in _changed_collections(candidate, world.status_controls):
                        mutations[tool] = index
            calls = tuple(node.spec.tool_uses())
            if item.driver is EdgeDriver.TOOL_RESULT and any(
                use.access is ToolAccess.WRITE for use in calls
            ):
                writes.append(index)
            if item.driver in {EdgeDriver.TOOL_ERROR, EdgeDriver.TOOL_RESULT}:
                tool_calls.update(use.tool for use in calls)
            previous.append((item, node))
            timeline.append(time)

        if not script:
            script.append({"expect": {"status": "COMPLETED"}})
        nodes: list[JsonValue] = [
            node if root.is_root else f"{root.id}/{node}" for node in path.nodes
        ]
        checks: dict[str, JsonValue] = {"visited": nodes}
        if path.outcome is not None:
            checks["outcome"] = path.outcome
        if tool_calls:
            checks["tool_calls"] = dict(tool_calls)
        base["assert"] = checks
        deferred: set[tuple[int, Constraint]] = set()
        if issue is None and not needs_model:
            repeat = _repeated_read_problem(
                path, world, groups, previous, writes, timeline, deferred
            )
            if repeat is not None:
                repeat_reason, read = repeat
                issue = problem(DiagnosisCategory.DATA_CHANGES_MID_RUN, repeat_reason, read)
            elif deferred:
                metadata = base["generated"]
                assert isinstance(metadata, dict)
                edge_indices: list[JsonValue] = []
                edge_indices.extend(sorted({index for index, _ in deferred}))
                metadata["data_change_edges"] = edge_indices
        constraints = tuple(
            c
            for index, item in enumerate(path.steps)
            for c in item.constraints
            if c.tool
            and c.tool not in COUNTER_TOOLS
            and (isinstance(c.value, dict) or (index, c) not in deferred)
        )
        reason = issue.why if issue is not None else None
        if issue is None and model_item is not None:
            issue = problem(
                DiagnosisCategory.NEEDS_MODEL,
                f"Generating an action for {model_item.edge.id} requires model output.",
                model_item,
            )
        return GeneratedScenario(base, constraints, reason, needs_model, issue)


def _scenario_id(path: CoveragePath) -> str:
    suffix = "-simple" if path.criterion is CoverageCriterion.SIMPLE_PATHS else ""
    return f"generated-{path.id}{suffix}"


def _title(path: CoveragePath) -> str:
    last = path.nodes[-1] if path.nodes else "route"
    return f"Reach {last.rsplit('/', 1)[-1].replace('_', ' ')}"


def _frame(world: CoverageWorld, path: str) -> tuple[CompiledGraph | None, str]:
    *frames, node = path.split("/")
    graph = world.graph
    for frame in frames:
        candidate = next(
            (world.subgraphs.get(ref) for ref in sorted(graph.subgraph_refs()) if ref.id == frame),
            None,
        )
        if candidate is None:
            return None, node
        graph = candidate
    return graph, node


def _last_action(script: list[JsonValue]) -> int | None:
    for index in range(len(script) - 1, -1, -1):
        entry = script[index]
        if isinstance(entry, dict) and set(entry) & {"user", "event", "advance"}:
            return index
    return None


def _expect_wait(cursor: str, node: CompiledNode) -> dict[str, JsonValue]:
    if node.spec.ASKS_QUESTION:
        status = "AWAITING_INPUT"
    elif isinstance(node.spec, WaitEventSpec):
        status = "WAITING_EVENT"
    elif isinstance(node.spec, HandoffSpec):
        status = "WAITING_HUMAN"
    else:
        status = "WAITING_TIMER"
    return {"expect": {"cursor": cursor, "status": status}}


def _action(
    item: PathStep,
    node: CompiledNode,
    root: CompiledGraph,
    world: GenerationWorld,
    following: Sequence[PathStep],
    previous: Sequence[tuple[PathStep, CompiledNode]],
) -> tuple[JsonValue, str | None, bool]:
    if isinstance(node.spec, HandoffSpec) and item.edge.label == "release":
        return None, f"Releasing {item.edge.source} requires a human agent", False
    match item.driver:
        case EdgeDriver.BUTTON:
            if (
                isinstance(node.spec, ChooseSpec)
                and node.spec.choices
                and item.edge.label == "next"
                and item.button is None
            ):
                return None, f"no fixed choice reaches {item.edge.target}", False
            return {"user": {"button": item.button or FIRST_OFFERED}}, None, False
        case EdgeDriver.TEXT:
            if isinstance(node.spec, CollectSpec):
                if item.edge.label == "attachment":
                    return None, None, True
                return _collect(node.spec, item, following, world)
            sample = world.model_utterance or "What is the status?"
            return {"user": sample}, None, world.model_utterance is None
        case EdgeDriver.EVENT:
            action, reason = _event(item, node, world, following, previous)
            return action, reason, False
        case EdgeDriver.TIMER | EdgeDriver.PROMPT_EXPIRY:
            duration = item.duration
            if item.driver is EdgeDriver.PROMPT_EXPIRY:
                duration = getattr(node.spec, "prompt_ttl", None)
                if duration is None and root.spec.defaults:
                    duration = root.spec.defaults.prompt_ttl
                duration = duration if duration is not None else "24h"
            if isinstance(duration, str) and re.fullmatch(r"params\.[a-zA-Z_]\w*", duration):
                frame, _ = _frame(world.coverage, item.edge.source)
                if frame is not None:
                    parameter = frame.spec.params.get(duration.removeprefix("params."))
                    duration = parameter if isinstance(parameter, (str, int)) else None
            if isinstance(duration, int) and duration > 0:
                return {"advance": duration}, None, False
            if isinstance(duration, str) and DURATION_LITERAL.fullmatch(duration):
                return {"advance": duration}, None, False
            return None, f"the timer at {item.edge.source} has no fixed duration", False
        case EdgeDriver.MODEL:
            return None, None, world.model_utterance is None
        case _:
            return None, None, False


def _collect(
    spec: CollectSpec,
    item: PathStep,
    following: Sequence[PathStep],
    world: GenerationWorld,
) -> tuple[JsonValue, str | None, bool]:
    if "text" not in spec.accept:
        return None, f"{item.edge.source} does not collect text", False
    value = _expected(following, spec.save_as)
    if value is not None and item.edge.label == "next":
        return {"user": str(value)}, None, False
    if item.edge.label != "next":
        return {"user": "not available"}, None, world.model_utterance is None
    if spec.slot.extract == "model":
        return (
            {"user": world.model_utterance or "I need help with this"},
            None,
            world.model_utterance is None,
        )
    if spec.slot.pattern:
        return None, f"{item.edge.source} needs a matching text sample", False
    sample = (
        "100" if spec.slot.type.lower() in {"int", "number", "decimal", "float"} else "Test input"
    )
    return {"user": world.model_utterance or sample}, None, world.model_utterance is None


def _event(
    item: PathStep,
    node: CompiledNode,
    world: GenerationWorld,
    following: Sequence[PathStep],
    previous: Sequence[tuple[PathStep, CompiledNode]],
) -> tuple[JsonValue, str | None]:
    source = next((entry for entry in world.events if entry.name == item.source), None)
    if source is None or not isinstance(node.spec, WaitEventSpec):
        return None, f"there is no event source registered for {item.edge.source}"
    key = _event_key(item, node.spec, source.correlation_source, previous)
    if key is None:
        return None, f"the correlation key at {item.edge.source} cannot be reproduced"
    body: dict[str, JsonValue] = {"source": source.name, "key": f"${key}"}
    if source.status_field:
        path = f"{node.spec.save_as}.{source.status_field}"
        allowed = [status.value for status in source.statuses]
        expected = _expected(following, path)
        if isinstance(expected, str) and expected not in allowed:
            return None, f"{source.name} cannot send status {expected} after {item.edge.source}"
        excluded = {
            c.value
            for step in following
            for c in step.constraints
            if c.path == path and c.operator == "!=" and not isinstance(c.value, dict)
        }
        status = (
            expected
            if isinstance(expected, str) and expected in allowed
            else next((value for value in allowed if value not in excluded), None)
        )
        if status is not None:
            body["status"] = status
        else:
            return None, f"no event status satisfies the route after {item.edge.source}"
    return {"event": body}, None


def _event_key(
    item: PathStep,
    spec: WaitEventSpec,
    source: str,
    previous: Sequence[tuple[PathStep, CompiledNode]],
) -> str | None:
    key = spec.key
    if key is None:
        prefix = item.edge.source.rpartition("/")[0]
        for earlier, prior in reversed(previous):
            act = prior.spec
            if (
                earlier.edge.source.rpartition("/")[0] == prefix
                and isinstance(act, ActSpec)
                and act.correlate is not None
                and act.correlate.source == source
                and isinstance(act.correlate.key, str)
                and act.correlate.key.startswith("result.")
            ):
                key = act.save_as + act.correlate.key.removeprefix("result")
                break
    return key if isinstance(key, str) and _CTX_PATH.fullmatch(key) else None


def _status_action(
    item: PathStep,
    node: CompiledNode,
    action: JsonValue,
    world: GenerationWorld,
    following: Sequence[PathStep],
    previous: Sequence[tuple[PathStep, CompiledNode]],
) -> tuple[JsonValue, str | None]:
    if not isinstance(action, dict):
        return None, None
    timer = item.driver is EdgeDriver.TIMER
    wait = node.spec if isinstance(node.spec, WaitEventSpec) else None
    if wait is None and timer and isinstance(node.spec, WaitTimerSpec):
        frame = item.edge.source.rpartition("/")[0]
        wait = next(
            (
                prior.spec
                for earlier, prior in reversed(previous)
                if earlier.edge.source.rpartition("/")[0] == frame
                and isinstance(prior.spec, WaitEventSpec)
            ),
            None,
        )
    if wait is None:
        return None, None
    for control in world.status_controls:
        if control.source != wait.source:
            continue
        hint = item.source == control.hint
        if not (hint or timer):
            continue
        if hint and _repeated_hint(control, item, previous):
            return (
                None,
                f"{item.edge.source} needs a distinct second {control.hint} for the same record",
            )
        status = _next_status(control, following, across_timers=timer)
        if status is None:
            continue
        read = tool_name(control.read_tool)
        delta = action.get("advance")
        seconds = parse_duration(delta).total_seconds() if isinstance(delta, str) else delta
        if status == control.pending_status:
            if (
                timer
                and isinstance(seconds, (int, float))
                and seconds >= control.expires_after_seconds
            ):
                return (
                    None,
                    f"{item.edge.source} needs '{read}' to remain {status} past mock expiry",
                )
            continue
        if status not in control.settle_statuses:
            return None, f"{item.edge.source} cannot drive '{read}' to {status}"
        key = _event_key(item, wait, control.source, previous)
        if key is None:
            return None, f"{item.edge.source} cannot resolve the key for '{read}'"
        if hint:
            action["event"] = {
                "source": control.hint,
                "key": f"${key}",
                "status": status,
                "mode": "settled_hint",
            }
            return None, None
        return {
            "event": {
                "source": control.source,
                "key": f"${key}",
                "status": status,
                "mode": "settle",
            },
        }, None
    return None, None


def _next_status(
    control: StatusControl, following: Sequence[PathStep], *, across_timers: bool
) -> str | None:
    for step in following:
        if step.driver in {EdgeDriver.BUTTON, EdgeDriver.TEXT, EdgeDriver.EVENT, EdgeDriver.MODEL}:
            break
        if step.driver is EdgeDriver.TIMER and not across_timers:
            break
        for c in step.constraints:
            if (
                c.tool == control.read_tool
                and c.field == control.read_field
                and c.operator == "=="
                and isinstance(c.value, str)
            ):
                return c.value
    return None


def _repeated_hint(
    control: StatusControl, item: PathStep, previous: Sequence[tuple[PathStep, CompiledNode]]
) -> bool:
    for step, node in reversed(previous):
        if step.edge.source.rpartition("/")[0] != item.edge.source.rpartition("/")[0]:
            continue
        if (
            isinstance(node.spec, ActSpec)
            and node.spec.correlate is not None
            and node.spec.correlate.source == control.source
            and step.edge.label == "confirmed"
        ):
            break
        if step.edge.source == item.edge.source and step.source == control.hint:
            return True
    return False


def _changed_collections(action: JsonValue, controls: Sequence[StatusControl]) -> tuple[str, ...]:
    event = action.get("event") if isinstance(action, dict) else None
    if not isinstance(event, dict):
        return ()
    return tuple(
        tool
        for control in controls
        if event.get("source") == control.source
        or (event.get("mode") == "settled_hint" and event.get("source") == control.hint)
        for tool, status in control.collection_changes
        if status == event.get("status")
    )


def _collection_problem(
    item: PathStep,
    previous: Sequence[tuple[PathStep, CompiledNode]],
    mutations: Mapping[str, int],
) -> str | None:
    for c in item.constraints:
        if (
            c.tool is None
            or c.tool not in mutations
            or c.operator != "size=="
            or type(c.value) is not int
        ):
            continue
        change = mutations[c.tool]
        if not any(step.edge.source == c.writer_node for step, _ in previous[change + 1 :]):
            continue
        for step, _ in previous[:change]:
            if any(
                old.tool == c.tool
                and old.path == c.path
                and old.operator == "size=="
                and type(old.value) is int
                and 0 < old.value <= c.value
                for old in step.constraints
            ):
                return (
                    f"{item.edge.source} needs a new fixture collection after "
                    f"'{tool_name(c.tool)}' changed"
                )
    return None


def _expected(following: Sequence[PathStep], path: str) -> Scalar:
    return next(
        (
            c.value
            for item in following
            for c in item.constraints
            if c.path == path and c.operator == "==" and not isinstance(c.value, dict)
        ),
        None,
    )


type _ConstraintGroups = dict[tuple[int, str, bool], list[tuple[int, Constraint]]]


def _constraint_groups(path: CoveragePath) -> tuple[_ConstraintGroups, PathStep | None]:
    groups: _ConstraintGroups = defaultdict(list)
    last_visits: dict[str, int] = {}
    opaque: PathStep | None = None
    for index, item in enumerate(path.steps):
        last_visits[item.edge.source] = index
        for constraint in item.constraints:
            if constraint.operator == "OPAQUE":
                opaque = opaque or item
                continue
            writer = (
                last_visits.get(constraint.writer_node, index) if constraint.writer_node else index
            )
            key = (writer, constraint.path, constraint.operator.startswith("size"))
            groups[key].append((index, constraint))
    return groups, opaque


def _constraint_problem(
    path: CoveragePath, groups: _ConstraintGroups, opaque: PathStep | None
) -> tuple[DiagnosisCategory, str, PathStep, str | None] | None:
    for (index, field, size), sources in groups.items():
        constraints = [constraint for _, constraint in sources]
        if _contradictory(constraints, size=size):
            comparisons = "; ".join(
                fixture_condition(
                    constraint, constraint.writer_node or path.steps[check].edge.source
                )
                + f" on {path.steps[check].edge.id}"
                for check, constraint in sources
            )
            return (
                DiagnosisCategory.CONTRADICTORY_CONDITIONS,
                f"the conditions on {field} disagree: {comparisons}",
                path.steps[index],
                field,
            )
    if opaque is not None:
        return (
            DiagnosisCategory.NO_DRIVER,
            f"the condition at {opaque.edge.source} cannot be translated into test data",
            opaque,
            None,
        )
    return None


def _repeated_read_problem(
    path: CoveragePath,
    world: GenerationWorld,
    groups: _ConstraintGroups,
    visits: Sequence[tuple[PathStep, CompiledNode]],
    writes: Sequence[int],
    timeline: Sequence[RouteTime],
    deferred: set[tuple[int, Constraint]],
) -> tuple[str, PathStep] | None:
    driven = {(control.read_tool, control.read_field) for control in world.status_controls}
    read_counts = Counter(path.steps[index].edge.source for index in {key[0] for key in groups})
    earlier: dict[tuple[str, str, str, bool, object], list[tuple[int, list[Constraint]]]] = (
        defaultdict(list)
    )
    provenance: ArgumentProvenance | None = None
    for (index, field, size), sources in sorted(groups.items()):
        item = path.steps[index]
        read = item.edge.source
        node = visits[index][1]
        if read_counts[read] < 2 or not isinstance(node.spec, FetchSpec):
            continue
        segment = bisect_left(writes, index)
        for name, call in node.spec.calls.items():
            slot = call.save_as
            if slot is None or not _under(field, slot):
                continue
            tool = call.tool
            checks = [
                (check, c)
                for check, c in sources
                if c.tool == tool
                and c.writer_node == read
                and not isinstance(c.value, dict)
                and (tool, c.field) not in driven
            ]
            current = sorted(
                (c for _, c in checks),
                key=lambda c: c.operator.removeprefix("size") != "==",
            )
            if not checks:
                continue
            if provenance is None:
                provenance = ArgumentProvenance(world.coverage, path.steps, timeline)
            revision = provenance.revision(node, name, call.input, index)
            matching = earlier[read, tool, field, size, revision]
            for earlier_segment, previous in matching:
                if not _contradictory((*previous, *current), size=size):
                    continue
                if earlier_segment != segment:
                    deferred.update(checks)
                    continue
                pair = next(
                    (
                        (old, new)
                        for old in previous
                        for new in current
                        if _contradictory((old, new), size=size)
                    ),
                    None,
                )
                before, after = ((pair[0],), (pair[1],)) if pair else (previous, current)
                expected_before = "; ".join(fixture_condition(c, read) for c in before)
                expected_after = "; ".join(fixture_condition(c, read) for c in after)
                return (
                    f"At the earlier read, {expected_before}; "
                    f"at the later read, {expected_after}. One fixed fixture cannot meet both.",
                    item,
                )
            matching.append((segment, current))
    return None


def _under(path: str, parent: str) -> bool:
    return path == parent or path.startswith((f"{parent}.", f"{parent}["))


def fixture_condition(constraint: Constraint, location: str) -> str:
    value = constraint.value
    operator = constraint.operator.removeprefix("size")
    if constraint.operator.startswith("size"):
        if operator == "==" and value == 0:
            return f"{location} finds no records"
        if operator == "!=" and value == 0:
            return f"{location} finds at least 1 record"
        quantity = {
            "==": "exactly",
            "!=": "a number of records other than",
            "<": "fewer than",
            "<=": "at most",
            ">": "more than",
            ">=": "at least",
        }.get(operator, operator)
        if operator == "!=":
            return f"{location} finds {quantity} {value}"
        noun = "record" if value == 1 else "records"
        return f"{location} finds {quantity} {value} {noun}"
    relation = {
        "==": "is",
        "!=": "is not",
        "<": "is less than",
        "<=": "is at most",
        ">": "is greater than",
        ">=": "is at least",
    }.get(operator, operator)
    field = field_name(constraint.field or constraint.path)
    return f"the {field!r} value at {location} {relation} {value!r}"


def _contradictory(constraints: Sequence[Constraint], *, size: bool) -> bool:
    equality = [
        c.value
        for c in constraints
        if c.operator.removeprefix("size") == "==" and not isinstance(c.value, dict)
    ]
    excluded = [c.value for c in constraints if c.operator.removeprefix("size") == "!="]
    if equality and (any(value != equality[0] for value in equality) or equality[0] in excluded):
        return True
    bounds = [
        (c.operator.removeprefix("size"), c.value)
        for c in constraints
        if type(c.value) in {int, float}
        and c.operator.removeprefix("size") in {"<", "<=", ">", ">="}
    ]
    numeric = [(op, value) for op, value in bounds if isinstance(value, (int, float))]
    comparisons = {"<": lt, "<=": le, ">": gt, ">=": ge}
    if equality and isinstance(equality[0], (int, float)):
        return any(not comparisons[op](equality[0], value) for op, value in numeric)
    low = [(value, op == ">") for op, value in numeric if op in {">", ">="}]
    high = [(value, op == "<") for op, value in numeric if op in {"<", "<="}]
    if size:
        low.append((0, False))
    if not low or not high:
        return False
    lo, strict_lo = max(low)
    hi, strict_hi = min(high, key=lambda bound: (bound[0], not bound[1]))
    return lo > hi or (lo == hi and (strict_lo or strict_hi or lo in excluded))
