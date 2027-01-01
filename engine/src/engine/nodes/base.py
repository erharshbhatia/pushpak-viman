"""`NodeExecutor` and its registration (`@register_node`), keyed by the node spec class.

A new node type is one module: a spec class (`engine.graph.spec.nodes`) and an executor
class decorated with `@register_node`. Nothing central changes.
"""

from typing import ClassVar, Protocol

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.context import NodeContext
from engine.nodes.results import NodeResult


class NodeExecutor(Protocol):
    """Performs one node type's work. Pure with respect to storage: reads the context,
    returns a `NodeResult`; the walker records the visit and applies its effects."""

    spec: ClassVar[type[NodeSpecBase]]

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult: ...


_EXECUTORS: dict[type[NodeSpecBase], NodeExecutor] = {}


def register_node[E: type[NodeExecutor]](executor: E) -> E:
    """Class decorator: register one executor instance for `executor.spec`."""
    spec = executor.spec
    existing = _EXECUTORS.get(spec)
    if existing is not None and type(existing) is not executor:
        raise ValueError(f"{spec.NODE_TYPE} already has executor {type(existing).__name__}")
    _EXECUTORS[spec] = executor()
    return executor


def registered_executors() -> dict[type[NodeSpecBase], NodeExecutor]:
    """A snapshot of the registered executors (bootstrap builds the registry from it)."""
    return dict(_EXECUTORS)


def spec_as[S: NodeSpecBase](spec: NodeSpecBase, kind: type[S]) -> S:
    """Narrow the spec an executor received to its own spec class."""
    if not isinstance(spec, kind):
        raise TypeError(f"expected {kind.__name__}, got {type(spec).__name__}")
    return spec
