"""Node spec classes, one module per node type (graph-format §6.4).

Importing this package registers the v0 node types. Executors import their spec
class from its module, e.g. `from engine.graph.spec.nodes.collect import CollectSpec`.
"""

from engine.graph.spec.nodes import (
    act,
    agent,
    branch,
    choose,
    collect,
    complete,
    confirm,
    decide,
    extract,
    fail,
    fetch,
    handoff,
    inform,
    respond,
    set,
    subgraph,
    wait_event,
    wait_timer,
)
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.registry import node_adapter, node_spec_class, register_node_spec

__all__ = [
    "NodeSpecBase",
    "act",
    "agent",
    "branch",
    "choose",
    "collect",
    "complete",
    "confirm",
    "decide",
    "extract",
    "fail",
    "fetch",
    "handoff",
    "inform",
    "node_adapter",
    "node_spec_class",
    "register_node_spec",
    "respond",
    "set",
    "subgraph",
    "wait_event",
    "wait_timer",
]
