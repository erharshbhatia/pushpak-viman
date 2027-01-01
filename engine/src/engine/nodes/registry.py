"""`ExecutorRegistry`: the executors a walker may use, looked up by node spec class."""

from collections.abc import Iterable, Mapping

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.nodes.base import NodeExecutor


class ExecutorRegistry:
    def __init__(self, executors: Mapping[type[NodeSpecBase], NodeExecutor]) -> None:
        self._executors = dict(executors)

    def get(self, spec: NodeSpecBase) -> NodeExecutor | None:
        return self._executors.get(type(spec))

    def executors(self) -> Mapping[type[NodeSpecBase], NodeExecutor]:
        return dict(self._executors)

    def node_types(self) -> frozenset[str]:
        return frozenset(spec.NODE_TYPE for spec in self._executors)

    def with_overrides(self, executors: Iterable[NodeExecutor]) -> "ExecutorRegistry":
        """A copy where `executors` replace or add entries (tests, further node modules)."""
        merged = dict(self._executors)
        merged.update({executor.spec: executor for executor in executors})
        return ExecutorRegistry(merged)
