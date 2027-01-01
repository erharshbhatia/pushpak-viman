"""Where the value of an expression comes from, followed back through the graph's own slots.

A slot is *said* when something the customer said, or a model read or wrote, decides its value:
an accepted start input, an answer (`COLLECT`, `EXTRACT`), a model's output, `turn.*`, a pick
among options that are said themselves, or a `SET` that copies one of these. What a tool, an
event, a policy or a subgraph returned is not: the server answered it. A connector still has to
decide whether that answer may be given to this caller; no graph analysis can.

A slot is *personal* when it is declared `pii`, or copies a value that is.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping

from engine.expr.port import CompiledExpr, Operand, OperandKind, PathPart
from engine.graph.compiled import CompiledGraph, site_key
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.agent import AgentSpec
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.extract import ExtractSpec
from engine.graph.spec.nodes.set import SetSpec

type Path = tuple[PathPart, ...]
type Reason = Callable[[Path, CompiledExpr], str | None]

_OPAQUE = frozenset({OperandKind.OTHER, OperandKind.MAP})
"""Outcomes whose parts the parse does not list."""

PERSONAL_CONTACT_FIELDS = frozenset({"mobile", "channel_user_id"})


def yielded_paths(expr: CompiledExpr) -> tuple[Path, ...]:
    """The paths whose value the expression can yield. A condition that only picks between them
    is left out; when a part is computed, every path it reads counts."""
    if expr.is_literal:
        return ()
    outcomes = tuple(_leaves(expr.analysis.outcomes))
    if outcomes and not any(outcome.kind in _OPAQUE for outcome in outcomes):
        return tuple(outcome.path for outcome in outcomes if outcome.path is not None)
    return tuple(reference.path for reference in expr.analysis.references)


def _leaves(operands: Iterable[Operand]) -> Iterator[Operand]:
    for operand in operands:
        if operand.kind is OperandKind.LIST:
            yield from _leaves(operand.items)
        else:
            yield operand


def is_passed_on(expr: CompiledExpr) -> bool:
    """Whether the expression yields the values it reads as they are, computing nothing."""
    return not any(leaf.kind in _OPAQUE for leaf in _leaves(expr.analysis.outcomes))


def said_slots(graph: CompiledGraph) -> Mapping[str, str]:
    """Every slot whose value the customer or a model decides, with how."""
    said = dict.fromkeys(graph.spec.accepted_slots().values(), "a message may fill it at start")
    for node_id, node in graph.spec.nodes.items():
        if isinstance(node, CollectSpec | ExtractSpec):
            said.setdefault(ctx_slot(node.save_as), f"'{node_id}' saves what the customer says")
        elif isinstance(node, AgentSpec):
            said.setdefault(ctx_slot(node.save_as), f"'{node_id}' saves what a model writes")
    _spread(graph, said, lambda path, _: said_path(path, said))
    return said


def said_path(path: Path, said: Mapping[str, str]) -> str | None:
    """How the customer or a model decides the value at `path`, or None."""
    if path[0] == "turn":
        return "it is the customer's message"
    if path[0] == "ctx" and len(path) > 1:
        return said.get(str(path[1]))
    return None


def personal_slots(graph: CompiledGraph, typed: Reason | None = None) -> Mapping[str, str]:
    """Every slot declared `pii`, or that copies personal data, with why. `typed` adds what the
    declared types say about a path."""
    personal = {
        name: f"'{name}' is declared pii" for name, slot in graph.spec.context.items() if slot.pii
    }

    def why(path: Path, expr: CompiledExpr) -> str | None:
        return personal_path(path, personal) or (typed(path, expr) if typed else None)

    _spread(graph, personal, why)
    return personal


def personal_path(path: Path, personal: Mapping[str, str]) -> str | None:
    """Why the value at `path` is personal by the graph's own declarations, or None."""
    if path[0] == "ctx" and len(path) > 1:
        return personal.get(str(path[1]))
    if path[:2] == ("conversation", "contact") and (
        len(path) == 2 or path[2] in PERSONAL_CONTACT_FIELDS
    ):
        return "it is the customer's contact address"
    if path == ("conversation",):
        return "it holds the customer's contact address"
    return None


def _spread(graph: CompiledGraph, marked: dict[str, str], why: Reason) -> None:
    """Carry a mark along every copy between slots until nothing changes."""
    copies = list(_copies(graph))
    changed = True
    while changed:
        changed = False
        for slot, node_id, expr in copies:
            if slot in marked:
                continue
            reason = next(filter(None, (why(path, expr) for path in yielded_paths(expr))), None)
            if reason is not None:
                marked[slot] = f"'{node_id}' copies it: {reason}"
                changed = True


def _copies(graph: CompiledGraph) -> Iterator[tuple[str, str, CompiledExpr]]:
    for node_id, node in graph.nodes.items():
        spec = node.spec
        if isinstance(spec, SetSpec):
            sites = [(ctx_slot(path), site_key(("set", path))) for path in spec.set]
        elif isinstance(spec, ChooseSpec) and spec.options is not None:
            sites = [(ctx_slot(spec.save_as), "options")]
        else:
            continue
        for slot, key in sites:
            expr = node.exprs.get(key)
            if expr is not None:
                yield slot, node_id, expr
