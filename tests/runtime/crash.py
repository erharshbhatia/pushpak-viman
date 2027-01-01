"""Simulated worker crashes: an executor that dies mid-node (the lease stays held)."""

from typing import ClassVar

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.base import NodeExecutor
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import NodeResult


class SimulatedCrash(BaseException):
    """The process died: nothing after this point runs (BaseException, like a kill)."""


def crashing_registry(spec: type[NodeSpecBase], *, times: int = 1) -> ExecutorRegistry:
    """The core executors, except that `spec` nodes crash the first `times` visits."""
    core = core_executor_registry()

    class Crashing:
        spec: ClassVar[type[NodeSpecBase]]
        remaining = times

        async def execute(self, node: NodeSpecBase, ctx: NodeContext) -> NodeResult:
            if Crashing.remaining > 0:
                Crashing.remaining -= 1
                raise SimulatedCrash(f"crash at {ctx.node.id}")
            delegate = core.get(node)
            assert delegate is not None
            return await delegate.execute(node, ctx)

    Crashing.spec = spec
    return core.with_overrides([Crashing()])


class ExecutorBug(RuntimeError):
    """An executor defect (a plain exception, unlike a process crash)."""


def failing_registry(spec: type[NodeSpecBase]) -> ExecutorRegistry:
    """The core executors, except that `spec` nodes always raise `ExecutorBug`."""

    class Failing:
        async def execute(self, node: NodeSpecBase, ctx: NodeContext) -> NodeResult:
            raise ExecutorBug(f"bug at {ctx.node.id}")

    failing: NodeExecutor = type("Failing", (Failing,), {"spec": spec})()
    return core_executor_registry().with_overrides([failing])
