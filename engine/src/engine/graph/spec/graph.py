"""`GraphSpec`: one graph file as typed models (graph-format §2), and parsing into it.

Parsing validates the top-level sections with `GraphSpec` and every node with the node
registry's discriminated union, so an unknown key, a wrong type, or an unknown node type is
reported (V001) with its YAML path.
"""

from collections.abc import Mapping, Sequence

from pydantic import Field, ValidationError
from pydantic_core import ErrorDetails

from engine.graph.diagnostics import Diagnostic, DiagnosticFactory
from engine.graph.positions import SourceMap, YamlPath
from engine.graph.spec import nodes as _registered_nodes  # noqa: F401  (registers v0 types)
from engine.graph.spec.common import SpecModel
from engine.graph.spec.context import ContextSlotSpec, TypeDeclSpec
from engine.graph.spec.manifest import (
    DefaultsSpec,
    GraphKind,
    GraphManifest,
    IntentSpec,
    InterfaceSpec,
    RequiresSpec,
)
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.registry import node_adapter, node_spec_class
from engine.graph.spec.passing import AcceptSpec, OfferSpec
from engine.graph.spec.policies import PolicySpec
from engine.graph.spec.responses import ResponseSpec

STRUCTURE = "V001"
type ParamValue = str | bool | int | float


class GraphSpec(SpecModel):
    graph: GraphManifest
    intents: list[IntentSpec] | None = None
    interface: InterfaceSpec | None = None
    requires: RequiresSpec | None = None
    params: dict[str, ParamValue] = Field(default_factory=dict)
    types: dict[str, TypeDeclSpec] = Field(default_factory=dict)
    context: dict[str, ContextSlotSpec] = Field(default_factory=dict)
    entry: str
    defaults: DefaultsSpec | None = None
    nodes: dict[str, NodeSpecBase] = Field(min_length=1)
    policies: dict[str, PolicySpec] = Field(default_factory=dict)
    responses: dict[str, ResponseSpec] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    accepts: dict[str, AcceptSpec] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Start inputs this root graph takes, by vocabulary name. Left out of the dump
    when empty, so a graph without them keeps its stored checksum."""
    offers: dict[str, OfferSpec] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Values this root graph makes available once it has `COMPLETED`, by vocabulary name. Left out
    of the dump when empty."""

    @property
    def ref(self) -> str:
        return f"{self.graph.id}@{self.graph.version}"

    @property
    def is_root(self) -> bool:
        return self.graph.kind is GraphKind.ROOT

    def accepted_slots(self) -> dict[str, str]:
        """Each accepted name → the `ctx` slot it lands in, in declaration order."""
        return {name: accept.slot(name) for name, accept in self.accepts.items()}


def parse_graph_spec(data: Mapping[str, object], source: SourceMap) -> GraphSpec | list[Diagnostic]:
    """Validate loaded data into a `GraphSpec`, or V001 diagnostics with YAML paths."""
    factory = DiagnosticFactory(source)
    diagnostics: list[Diagnostic] = []
    raw_nodes = data.get("nodes")
    parsed_nodes: dict[str, NodeSpecBase] = {}
    if isinstance(raw_nodes, Mapping):
        adapter = node_adapter()
        for node_id, raw in raw_nodes.items():
            try:
                parsed_nodes[str(node_id)] = adapter.validate_python(raw)
            except ValidationError as error:
                node_path = ("nodes", str(node_id))
                found = _errors(error.errors(), node_path, factory, data=raw)
                diagnostics.extend(found)
                diagnostics.extend(_shape_errors(raw, node_path, factory, found))
    header = {**data, "nodes": parsed_nodes if isinstance(raw_nodes, Mapping) else raw_nodes}
    try:
        spec = GraphSpec.model_validate(header)
    except ValidationError as error:
        errors = [e for e in error.errors() if not _is_empty_nodes_echo(e, diagnostics)]
        diagnostics.extend(_errors(errors, (), factory, data=data))
        return diagnostics
    return diagnostics or spec


def _shape_errors(
    raw: object, node_path: YamlPath, factory: DiagnosticFactory, found: Sequence[Diagnostic]
) -> list[Diagnostic]:
    """Whole-node problems a failed node would only show once its fields validate (G-03)."""
    if not isinstance(raw, Mapping):
        return []
    spec = node_spec_class(str(raw.get("type")))
    if spec is None:
        return []
    said = {d.message for d in found}
    return [
        factory.at(STRUCTURE, node_path, problem)
        for problem in spec.shape_problems(raw)
        if not any(problem in message for message in said)
    ]


def _is_empty_nodes_echo(error: ErrorDetails, node_diagnostics: Sequence[Diagnostic]) -> bool:
    # When every node failed, `nodes` is empty and also fails `min_length`; skip the echo.
    return bool(node_diagnostics) and tuple(error["loc"]) == ("nodes",)


def _errors(
    errors: Sequence[ErrorDetails],
    prefix: YamlPath,
    factory: DiagnosticFactory,
    *,
    data: object,
) -> list[Diagnostic]:
    """One diagnostic per YAML path; union alternatives on one path are merged."""
    by_path: dict[YamlPath, list[str]] = {}
    for error in errors:
        path = (*prefix, *_clean_loc(tuple(error["loc"]), data, error["type"]))
        messages = by_path.setdefault(path, [])
        message = _message(error)
        if message not in messages:
            messages.append(message)
    return [
        factory.at(
            STRUCTURE, path, msgs[0] if len(msgs) == 1 else "invalid value: " + "; or ".join(msgs)
        )
        for path, msgs in by_path.items()
    ]


def _clean_loc(loc: tuple[int | str, ...], data: object, error_type: str) -> YamlPath:
    """Keep only the loc segments that exist in the input data.

    Pydantic inserts union member tags into `loc` (`"CONFIRM"`, `"str"`, `"list[GuardedTarget]"`);
    they are not YAML keys. A missing field keeps its (absent) last segment.
    """
    path: list[int | str] = []
    current = data
    for index, segment in enumerate(loc):
        child = _child(current, segment)
        if child is not _ABSENT:
            path.append(segment)
            current = child
        elif index == len(loc) - 1 and error_type == "missing":
            path.append(segment)
    return tuple(path)


_ABSENT = object()


def _child(current: object, segment: int | str) -> object:
    if isinstance(current, Mapping) and segment in current:
        return current[segment]
    if isinstance(current, list) and isinstance(segment, int) and 0 <= segment < len(current):
        return current[segment]
    return _ABSENT


def _message(error: ErrorDetails) -> str:
    kind = error["type"]
    if kind == "extra_forbidden":
        return f"unknown field '{error['loc'][-1]}'"
    if kind == "missing":
        return f"missing required field '{error['loc'][-1]}'"
    if kind == "union_tag_invalid":
        details = error.get("ctx") or {}
        return f"unknown node type {details.get('tag')!r} (expected {details.get('expected_tags')})"
    if kind == "union_tag_not_found":
        return "node needs a 'type'"
    return str(error["msg"]).removeprefix("Value error, ")
