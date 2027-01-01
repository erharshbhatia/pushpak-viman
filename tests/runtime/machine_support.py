"""Crash injection for the state machine: every executor checks a switch before running."""

from dataclasses import dataclass
from typing import ClassVar

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.base import NodeExecutor
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import NodeResult
from tests.runtime.crash import SimulatedCrash


@dataclass
class CrashSwitch:
    armed: bool = False


def crash_switched_registry(switch: CrashSwitch) -> ExecutorRegistry:
    """The core executors; while `switch.armed`, the next node visit crashes (once)."""
    core = core_executor_registry()
    wrapped = [
        _Switched.for_spec(spec, delegate, switch) for spec, delegate in core.executors().items()
    ]
    return core.with_overrides(wrapped)


class _Switched:
    spec: ClassVar[type[NodeSpecBase]]

    def __init__(self, delegate: NodeExecutor, switch: CrashSwitch) -> None:
        self._delegate = delegate
        self._switch = switch

    @classmethod
    def for_spec(
        cls, spec: type[NodeSpecBase], delegate: NodeExecutor, switch: CrashSwitch
    ) -> NodeExecutor:
        subclass = type(f"Switched{spec.NODE_TYPE}", (cls,), {"spec": spec})
        executor: NodeExecutor = subclass(delegate, switch)
        return executor

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        if self._switch.armed:
            self._switch.armed = False
            raise SimulatedCrash(f"crash at {ctx.node.id}")
        return await self._delegate.execute(spec, ctx)
