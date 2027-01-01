"""The executors that need no tools and no model: the basic set and `HANDOFF`. Importing
this module registers them.

Other node modules register theirs the same way: `FETCH`/`ACT`, `EXTRACT`/`AGENT` — one
module each with `@register_node`, imported by bootstrap.
"""

from engine.nodes import (
    branch,
    choose,
    collect,
    complete,
    confirm,
    decide,
    fail,
    handoff,
    inform,
    respond,
    set,
    subgraph,
    wait_event,
    wait_timer,
)
from engine.nodes.base import registered_executors
from engine.nodes.registry import ExecutorRegistry

MODULES = (
    branch,
    choose,
    collect,
    complete,
    confirm,
    decide,
    fail,
    handoff,
    inform,
    respond,
    set,
    subgraph,
    wait_event,
    wait_timer,
)


def core_executor_registry() -> ExecutorRegistry:
    """Every executor registered so far (the basic set, plus any other imported node modules)."""
    return ExecutorRegistry(registered_executors())
