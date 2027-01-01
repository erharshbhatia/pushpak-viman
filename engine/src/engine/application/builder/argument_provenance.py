"""Replay the facts visible to call arguments, without running tools or models."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from engine.application.builder.coverage import CoverageWorld
from engine.domain.coverage import PathStep
from engine.domain.facts import Fact, Provenance
from engine.domain.values import JsonValue
from engine.expr.functions import parse_duration
from engine.expr.port import Activation, CompiledExpr, ExpressionEvaluationError, PathPart
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.compiled import CompiledGraph, CompiledNode, GraphRef, site_key
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.context import observation
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.complete import CompleteSpec
from engine.graph.spec.nodes.set import SetSpec
from engine.graph.spec.nodes.subgraph import WHOLE_CONTEXT, SubgraphSpec
from engine.graph.spec.nodes.wait_event import WaitEventSpec
from engine.observability.logging import get_logger
from engine.runtime.frames import apply_writes

_ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)
log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RouteTime:
    elapsed: timedelta = timedelta()
    unknown_advances: int = 0
    wake: int = -1
    wake_elapsed: timedelta = timedelta()
    turn: int | None = None

    @property
    def clock(self) -> tuple[timedelta, int]:
        return self.elapsed, self.unknown_advances

    def after(self, action: JsonValue, index: int) -> "RouteTime":
        if not isinstance(action, dict):
            return self
        if "advance" in action:
            advance = action["advance"]
            try:
                delta = (
                    parse_duration(advance)
                    if isinstance(advance, str)
                    else timedelta(seconds=advance)
                    if isinstance(advance, int) and not isinstance(advance, bool)
                    else None
                )
                elapsed = self.elapsed + delta if delta is not None else self.elapsed
                _ = _ORIGIN + elapsed
            except (ValueError, OverflowError):
                delta, elapsed = None, self.elapsed
            if delta is None:
                return replace(
                    self, unknown_advances=self.unknown_advances + 1, wake=index, turn=None
                )
            if delta > timedelta():
                return replace(self, elapsed=elapsed, wake_elapsed=elapsed, wake=index, turn=None)
        if "user" in action:
            return replace(self, wake_elapsed=self.elapsed, wake=index, turn=index)
        event = action.get("event")
        if isinstance(event, dict) and event.get("mode") != "settle":
            return replace(self, wake_elapsed=self.elapsed, wake=index, turn=None)
        return self


@dataclass(frozen=True, slots=True)
class _Symbol:
    key: object


@dataclass(frozen=True, slots=True, kw_only=True)
class _Observation(Provenance):
    epoch: int
    symbol: _Symbol | None
    edits: tuple[tuple[tuple[str, ...], object], ...] = ()


@dataclass(frozen=True, slots=True)
class _Frame:
    graph: CompiledGraph
    context: Mapping[str, Fact] = field(default_factory=dict)
    inputs: Mapping[str, Fact] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Expiry:
    index: int


def _overlaps(left: tuple[PathPart, ...], right: tuple[PathPart, ...]) -> bool:
    depth = min(len(left), len(right))
    return left[:depth] == right[:depth]


def _symbol_at(provenance: _Observation, parts: tuple[PathPart, ...]) -> _Symbol | None:
    symbol = provenance.symbol
    edits = tuple((path, value) for path, value in provenance.edits if _overlaps(path, parts))
    return _Symbol((symbol, edits)) if edits else symbol


def _visible(
    fact: Fact, time: RouteTime, parts: tuple[PathPart, ...] = ()
) -> Value | Unknown | _Symbol:
    provenance = fact.provenance
    assert isinstance(provenance, _Observation)
    if (provenance.max_age is not None or provenance.realtime) and (
        provenance.epoch != time.unknown_advances
    ):
        return _Symbol(("uncertain age", provenance, time.clock))
    if not fact.is_fresh(now=_ORIGIN + time.elapsed, wake_started_at=_ORIGIN + time.wake_elapsed):
        return UNKNOWN
    return _symbol_at(provenance, parts) or fact.value


def _key(value: Value | Unknown | _Symbol) -> object:
    if isinstance(value, dict):
        return (dict, tuple((k, _key(v)) for k, v in sorted(value.items())))
    if isinstance(value, list):
        return (list, tuple(_key(v) for v in value))
    return (type(value), value)


def _apply(context: Mapping[str, Fact], writes: Mapping[str, Fact | None]) -> dict[str, Fact]:
    updated = dict(context)
    for target, write in writes.items():
        _, slot, *fields = target.split(".")
        previous = updated.get(slot)
        updated = apply_writes(updated, {target: write})
        current = updated.get(slot)
        if not fields or current is None:
            continue
        provenance = current.provenance
        assert isinstance(provenance, _Observation)
        prior = previous.provenance if previous is not None else None
        assert prior is None or isinstance(prior, _Observation)
        if provenance.symbol is None and (prior is None or prior.symbol is None):
            continue
        base = (
            prior.symbol
            if prior is not None and prior.symbol is not None
            else _Symbol(("prior value", _key(previous.value if previous is not None else UNKNOWN)))
        )
        path = tuple(fields)
        previous_edits = prior.edits if prior is not None else ()
        edits = tuple((p, v) for p, v in previous_edits if p[: len(path)] != path)
        value = UNKNOWN if write is None else provenance.symbol or write.value
        updated[slot] = replace(
            current,
            provenance=replace(provenance, symbol=base, edits=(*edits, (path, _key(value)))),
        )
    return updated


class ArgumentProvenance:
    def __init__(
        self, world: CoverageWorld, steps: Sequence[PathStep], timeline: Sequence[RouteTime]
    ) -> None:
        self._world = world
        self._steps = steps
        self._time = timeline
        self._frames: dict[int, _Frame] = {}
        try:
            self._walk(_Frame(world.graph), "", 0)
        except Exception as error:
            self._frames.clear()
            log.warning("generation.provenance_unavailable", error_type=type(error).__name__)

    def revision(self, node: CompiledNode, call: str, fields: Iterable[str], index: int) -> object:
        frame = self._frames.get(index)
        if frame is None:
            return ("unresolved frame", index)
        try:
            return tuple(
                (
                    name,
                    _key(
                        self._evaluate(
                            frame, node.exprs.get(site_key(("calls", call, "input", name))), index
                        )
                    ),
                )
                for name in sorted(fields)
            )
        except Exception as error:
            log.warning("generation.argument_unavailable", error_type=type(error).__name__)
            return ("unresolved argument", index)

    def _evaluate(
        self, frame: _Frame, expr: CompiledExpr | None, index: int
    ) -> Value | Unknown | _Symbol:
        if expr is None:
            return _Symbol(("uncompiled expression", index))
        time = self._time[index]
        context = {name: _visible(fact, time) for name, fact in frame.context.items()}
        inputs = {name: _visible(fact, time) for name, fact in frame.inputs.items()}
        dynamic = {
            "now": time.clock,
            "turn": time.turn,
            "conversation": time.wake,
            "traversal": "same traversal",
        }
        dependencies: list[object] = []
        symbolic = False
        for ref in sorted(expr.analysis.references, key=lambda ref: repr(ref.path)):
            root, *parts = ref.path
            if root in dynamic:
                symbolic = True
                dependencies.append((ref.path, dynamic[root]))
                continue
            values = (
                context if root == "ctx" else inputs if root == "input" else frame.graph.spec.params
            )
            selected = {str(parts[0]): values.get(str(parts[0]), UNKNOWN)} if parts else values
            if parts and root in {"ctx", "input"}:
                name = str(parts[0])
                fact = (frame.context if root == "ctx" else frame.inputs).get(name)
                if fact is not None and isinstance(selected[name], _Symbol):
                    selected = {name: _visible(fact, time, tuple(parts[1:]))}
            symbolic |= any(isinstance(value, _Symbol) for value in selected.values())
            dependencies.append(
                (ref.path, tuple((k, _key(v)) for k, v in sorted(selected.items())))
            )
        if not symbolic:
            try:
                return self._world.expressions.evaluate(
                    expr,
                    Activation(
                        ctx={k: v for k, v in context.items() if not isinstance(v, _Symbol)},
                        input={k: v for k, v in inputs.items() if not isinstance(v, _Symbol)},
                        params=frame.graph.spec.params,
                    ),
                )
            except ExpressionEvaluationError:
                return _Symbol(("unevaluable expression", index))
        return _Symbol((expr.source, tuple(dependencies)))

    def _observe(self, frame: _Frame, slot: str, value: Value | _Symbol, index: int) -> Fact:
        time = self._time[index]
        provenance = observation(frame.graph.spec.context.get(slot), _ORIGIN + time.elapsed)
        symbol = value if isinstance(value, _Symbol) else None
        return Fact(
            None if isinstance(value, _Symbol) else value,
            _Observation(
                source=provenance.source,
                observed_at=provenance.observed_at,
                max_age=provenance.max_age,
                realtime=provenance.realtime,
                epoch=time.unknown_advances,
                symbol=symbol,
            ),
        )

    def _bind(self, frame: _Frame, expr: CompiledExpr | None, slot: str, index: int) -> Fact | None:
        path = expr.analysis.simple_path if expr is not None else None
        if path is not None and len(path) == 2 and path[0] == "ctx":
            fact = frame.context.get(str(path[1]))
            return (
                fact
                if fact is not None and not isinstance(_visible(fact, self._time[index]), Unknown)
                else None
            )
        value = self._evaluate(frame, expr, index)
        return None if isinstance(value, Unknown) else self._observe(frame, slot, value, index)

    def _walk(
        self, frame: _Frame, prefix: str, index: int
    ) -> tuple[int, dict[str, Fact]] | _Expiry:
        cursor = frame.graph.entry
        while index <= len(self._steps):
            if not prefix and index < len(self._steps):
                source = self._steps[index].edge.source
                if "/" not in source:
                    cursor = source
            node = frame.graph.nodes.get(cursor)
            if node is None:
                break
            spec = node.spec
            if isinstance(spec, CompleteSpec):
                return index, {
                    name: fact
                    for name in spec.output
                    if (
                        fact := self._bind(
                            frame, node.exprs.get(site_key(("output", name))), name, index
                        )
                    )
                    is not None
                }
            writes: dict[str, Fact | None] = {}
            if isinstance(spec, SubgraphSpec):
                ref = GraphRef.parse(spec.graph)
                graph = self._world.subgraphs.get(ref) if ref is not None else None
                if graph is None or index >= len(self._steps):
                    break
                child_prefix = f"{prefix}{graph.id}/"
                if self._steps[index].edge.source.startswith(child_prefix) or (
                    self._steps[index].edge.source == f"{prefix}{cursor}"
                    and isinstance(graph.nodes[graph.entry].spec, CompleteSpec)
                ):
                    inputs = {
                        name: fact
                        for name in spec.input
                        if (
                            fact := self._bind(
                                frame, node.exprs.get(site_key(("input", name))), name, index
                            )
                        )
                        is not None
                    }
                    result = self._walk(_Frame(graph, inputs=inputs), child_prefix, index)
                    if isinstance(result, _Expiry):
                        if prefix:
                            return result
                        cursor = self._steps[result.index].edge.target
                        index = result.index + 1
                        continue
                    index, output = result
                    if spec.save_as == WHOLE_CONTEXT:
                        writes = {
                            f"ctx.{name}": fact
                            for name, fact in output.items()
                            if name in frame.graph.spec.context
                        }
                    elif spec.save_as is not None:
                        writes[spec.save_as] = self._returned_map(
                            frame, spec.save_as, output, index
                        )
            if index >= len(self._steps):
                break
            step = self._steps[index]
            if step.edge.source != f"{prefix}{cursor}":
                break
            self._frames[index] = frame
            if prefix and step.edge.label == "prompt_expiry":
                return _Expiry(index)
            if not isinstance(spec, SubgraphSpec):
                writes = self._writes(frame, node, step, index)
            frame = replace(frame, context=_apply(frame.context, writes))
            if prefix and not step.edge.target.startswith(prefix):
                break
            cursor = step.edge.target.removeprefix(prefix)
            index += 1
        return index, {}

    def _returned_map(
        self, frame: _Frame, target: str, output: Mapping[str, Fact], index: int
    ) -> Fact:
        values: dict[str, Value | Unknown] = {name: fact.value for name, fact in output.items()}
        symbols = tuple(
            (name, _symbol_at(fact.provenance, ()))
            for name, fact in sorted(output.items())
            if isinstance(fact.provenance, _Observation) and fact.provenance.symbol is not None
        )
        value = _Symbol((_key(values), symbols)) if symbols else values
        return self._observe(frame, ctx_slot(target), value, index)

    def _writes(
        self, frame: _Frame, node: CompiledNode, step: PathStep, index: int
    ) -> dict[str, Fact | None]:
        spec, label = node.spec, step.edge.label
        if (
            (isinstance(spec, ActSpec) and label != "confirmed")
            or (isinstance(spec, (CollectSpec, WaitEventSpec)) and label != "next")
            or (
                isinstance(spec, ChooseSpec)
                and label != "next"
                and label not in spec.answer_labels()
            )
            or label == "prompt_expiry"
        ):
            return {}
        writes: dict[str, Fact | None] = {}
        for site, target in spec.write_targets():
            slot = ctx_slot(target)
            value = (
                self._evaluate(frame, node.exprs.get(site_key(site)), index)
                if isinstance(spec, SetSpec)
                else _Symbol(("writer", index, target))
            )
            if isinstance(value, Unknown):
                writes[target] = None
                continue
            written = index if isinstance(spec, SetSpec) else index + 1
            writes[target] = self._observe(frame, slot, value, written)
        return writes
