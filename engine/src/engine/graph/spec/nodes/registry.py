"""Registry of node spec classes; the discriminated `NodeSpec` union is assembled from it.

Adding a node type is one new module with a `@register_node_spec` class (and, to execute it, an
executor registered against the same `NODE_TYPE`); nothing central is edited.
"""

from functools import cache
from typing import Annotated, Any, Union, cast

from pydantic import Field, TypeAdapter

from engine.graph.spec.nodes.base import NodeSpecBase

_SPECS: dict[str, type[NodeSpecBase]] = {}


def register_node_spec[S: type[NodeSpecBase]](spec: S) -> S:
    node_type = spec.NODE_TYPE
    if not node_type:
        raise ValueError(f"{spec.__name__} has no NODE_TYPE")
    existing = _SPECS.get(node_type)
    if existing is not None and existing is not spec:
        raise ValueError(f"node type {node_type} is already registered by {existing.__name__}")
    _SPECS[node_type] = spec
    _node_adapter.cache_clear()
    return spec


def node_spec_class(node_type: str) -> type[NodeSpecBase] | None:
    return _SPECS.get(node_type)


def node_types() -> frozenset[str]:
    return frozenset(_SPECS)


def node_adapter() -> TypeAdapter[NodeSpecBase]:
    """A validator for one node (a discriminated union on `type` over registered specs)."""
    return _node_adapter()


@cache
def _node_adapter() -> TypeAdapter[NodeSpecBase]:
    if not _SPECS:
        raise RuntimeError("no node spec classes registered; import engine.graph.spec.nodes")
    classes = tuple(_SPECS[name] for name in sorted(_SPECS))
    # A union assembled at runtime cannot be spelled statically; the adapter still yields
    # instances of the registered NodeSpecBase subclasses.
    union: Any = Union[classes] if len(classes) > 1 else classes[0]  # noqa: UP007
    return cast(
        TypeAdapter[NodeSpecBase],
        TypeAdapter(Annotated[union, Field(discriminator="type")]),
    )
