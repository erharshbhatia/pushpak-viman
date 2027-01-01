"""Check state requirements not expressible as a single starting fixture."""

import re
from collections.abc import Collection, Sequence
from operator import eq, ge, gt, le, lt, ne

from engine.application.builder.diagnosis import DiagnosisCategory, tool_name
from engine.domain.coverage import PathStep
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.decide import DecideSpec
from engine.graph.spec.nodes.fetch import FetchSpec
from engine.graph.spec.nodes.set import SetSpec
from engine.graph.spec.nodes.subgraph import SubgraphSpec

Visit = tuple[PathStep, CompiledNode]
_GET = "engine.counter.get"
_INCREMENT = "engine.counter.increment"
_RESET = "engine.counter.reset"
COUNTER_TOOLS = frozenset({_GET, _INCREMENT, _RESET})
_COMPARE = {"==": eq, "!=": ne, ">": gt, ">=": ge, "<": lt, "<=": le}
_UPDATE = re.compile(r"(ctx\.\w+)\s*([+-])\s*(\d+)")


def state_problem(
    item: PathStep,
    node: CompiledNode,
    graph: CompiledGraph,
    previous: Sequence[Visit],
    snapshot_reads: Collection[str],
) -> tuple[DiagnosisCategory, str, str] | None:
    frame = item.edge.source.rpartition("/")[0]
    decisions: dict[str, dict[str, bool]] = {}
    ints: dict[str, int] = {}
    reads: dict[str, str] = {}
    aliases: dict[str, tuple[str, str]] = {}
    counter_slots: set[str] = set()
    known_counters: set[str] = set()
    increments = 0
    for step, visited in previous:
        spec = visited.spec
        if (
            isinstance(spec, ActSpec)
            and spec.tool == _INCREMENT
            and step.edge.label in {"confirmed", "unknown"}
        ):
            increments += 1
        if step.edge.source.rpartition("/")[0] != frame:
            continue
        if isinstance(spec, SubgraphSpec) and spec.save_as == "ctx":
            decisions.clear()
            ints.clear()
            reads.clear()
            aliases.clear()
            counter_slots.clear()
            known_counters.clear()
        for _, path in spec.write_targets():
            reads.pop(path, None)
            aliases.pop(path, None)
            decisions.pop(path, None)
            counter_slots.discard(path)
            known_counters.discard(path)
            if not isinstance(spec, SetSpec):
                ints.pop(path, None)
        if isinstance(spec, SetSpec) and step.edge.label == "next":
            _assign(spec, ints, reads, aliases)
        elif isinstance(spec, FetchSpec) and step.edge.label == "next":
            for call in spec.calls.values():
                if call.save_as:
                    reads[call.save_as] = call.tool
                    if call.tool == _GET:
                        counter_slots.add(call.save_as)
                        if not call.optional:
                            known_counters.add(call.save_as)
        elif isinstance(spec, ActSpec) and spec.tool in {_INCREMENT, _RESET}:
            counter_slots.add(spec.save_as)
            if step.edge.label == "confirmed":
                known_counters.add(spec.save_as)
        elif isinstance(spec, DecideSpec) and step.edge.label == "next":
            default = _bounded_counter_decision(graph, spec, known_counters, increments)
            if default is not None:
                decisions[spec.save_as] = default
    if isinstance(node.spec, DecideSpec):
        default = _bounded_counter_decision(graph, node.spec, known_counters, increments)
        if default is not None:
            if item.edge.label == "unknown":
                return (
                    DiagnosisCategory.DATA_UNSATISFIABLE,
                    f"{item.edge.source} needs counter state that makes the decision inconclusive",
                    node.spec.save_as,
                )
            decisions[node.spec.save_as] = default
    for c in item.constraints:
        slot, _, field = c.path.removeprefix("ctx.").partition(".")
        slot = f"ctx.{slot}"
        cmp = _COMPARE.get(c.operator)
        if cmp is None:
            continue
        if field in decisions.get(slot, {}) and isinstance(c.value, bool):
            if not cmp(decisions[slot][field], c.value):
                return (
                    DiagnosisCategory.DATA_UNSATISFIABLE,
                    f"{item.edge.source} needs pre-existing counter state across turns",
                    c.path,
                )
        elif (
            field == "count"
            and slot in counter_slots
            and type(c.value) is int
            and (
                (c.operator == ">" and c.value >= increments)
                or (c.operator in {">=", "=="} and c.value > increments)
            )
        ):
            return (
                DiagnosisCategory.DATA_UNSATISFIABLE,
                f"{item.edge.source} needs more counter events than this route produces",
                c.path,
            )
        elif not field and slot in ints and type(c.value) is int and not cmp(ints[slot], c.value):
            writer = next(
                (
                    step.edge.id
                    for step, visited in reversed(previous)
                    if step.edge.source.rpartition("/")[0] == frame
                    and isinstance(visited.spec, SetSpec)
                    and slot in visited.spec.set
                ),
                None,
            )
            location = f" on {writer}" if writer else ""
            return (
                DiagnosisCategory.CONTRADICTORY_CONDITIONS,
                f"{item.edge.id} needs {slot} {c.operator} {c.value}; "
                f"this route sets it to {ints[slot]}{location}",
                slot,
            )
        elif (
            c.operator == "!="
            and isinstance(c.value, dict)
            and isinstance(reference := c.value.get("ctx"), str)
            and c.tool is not None
            and c.tool in snapshot_reads
            and aliases.get(reference) == (c.tool, c.field)
        ):
            return (
                DiagnosisCategory.DATA_CHANGES_MID_RUN,
                f"{item.edge.source} needs '{tool_name(c.tool)}' to return a changed value "
                "during the route",
                c.path,
            )
    return None


def _assign(
    spec: SetSpec,
    ints: dict[str, int],
    reads: dict[str, str],
    aliases: dict[str, tuple[str, str]],
) -> None:
    before = dict(ints)
    for path, value in spec.set.items():
        ints.pop(path, None)
        if type(value) is int:
            ints[path] = value
        elif isinstance(value, str):
            if re.fullmatch(r"-?\d+", value):
                ints[path] = int(value)
            elif (update := _UPDATE.fullmatch(value)) and update[1] in before:
                delta = int(update[3])
                ints[path] = before[update[1]] + (delta if update[2] == "+" else -delta)
            elif re.fullmatch(r"ctx\.\w+(?:\.\w+)*", value):
                source = ".".join(value.split(".")[:2])
                if source in reads:
                    aliases[path] = (reads[source], value[len(source) :].lstrip("."))


def _bounded_counter_decision(
    graph: CompiledGraph, spec: DecideSpec, slots: set[str], increments: int
) -> dict[str, bool] | None:
    policy = graph.policies.get(spec.policy)
    if policy is None or not slots:
        return None
    saw_counter = False
    for rule in policy.spec.rules:
        if rule.when in (True, "true"):
            if saw_counter and all(
                value in (True, False, "true", "false") for value in rule.then.values()
            ):
                return {
                    key: value is True or value == "true"
                    for key, value in rule.then.items()
                    if type(value) is bool or value in ("true", "false")
                }
            return None
        source = str(rule.when)
        first = source.split("&&", 1)[0].strip()
        match = re.fullmatch(r"(ctx\.\w+)\.count\s*(>=|>|==)\s*(\d+|params\.\w+)", first)
        if match is None or match[1] not in slots or "||" in source:
            return None
        bound = (
            graph.spec.params.get(match[3][7:]) if match[3].startswith("params.") else int(match[3])
        )
        if type(bound) is not int or _COMPARE[match[2]](increments, bound):
            return None
        if match[2] == "==" and bound <= increments:
            return None
        saw_counter = True
    return None
