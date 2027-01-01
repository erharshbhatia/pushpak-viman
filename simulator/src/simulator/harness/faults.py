from collections import defaultdict, deque

from engine.domain.traversal import TraversalId
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.results import CallScope
from simulator.driver import ActionFailed
from simulator.spec.script import FaultSpec


class VisitFaults:
    def __init__(self) -> None:
        self._pending: dict[tuple[str, str], deque[tuple[ToolError, int]]] = defaultdict(deque)
        self._unresolved: set[tuple[str, TraversalId | None, int | None]] = set()

    def arm(self, fault: FaultSpec) -> ActionFailed | None:
        if fault.node is None:
            return ActionFailed("a visit fault must name the node")
        category = {
            "error": ToolErrorCategory.TRANSIENT,
            "timeout": ToolErrorCategory.TRANSIENT,
            "failed": ToolErrorCategory.TRANSIENT,
            "unknown": ToolErrorCategory.UNKNOWN_OUTCOME,
        }.get(fault.kind)
        code = None
        if category is None and fault.kind.startswith("business_error."):
            category = ToolErrorCategory.BUSINESS_REJECTION
            code = fault.kind.removeprefix("business_error.")
        if category is None:
            return ActionFailed(f"unsupported visit fault {fault.kind!r}")
        failure = ToolError(
            category, business_reason=code, message="Simulated tool failure", sent=False
        )
        self._pending[fault.tool, fault.node].append((failure, fault.times))
        return None

    def take(self, tool: str, scope: CallScope, reconciling: bool) -> ToolError | None:
        if scope.node_id is None:
            return None
        visit = (tool, scope.traversal_id, scope.visit_seq)
        if visit in self._unresolved or reconciling:
            if visit in self._unresolved:
                self._unresolved.remove(visit)
                return ToolError(
                    ToolErrorCategory.UNKNOWN_OUTCOME, message="Simulated unreconciled tool result"
                )
            return None
        queue = self._pending.get((tool, scope.node_id))
        if not queue:
            return None
        failure, remaining = queue[0]
        if remaining == 1:
            queue.popleft()
        else:
            queue[0] = (failure, remaining - 1)
        if failure.category is ToolErrorCategory.UNKNOWN_OUTCOME:
            self._unresolved.add(visit)
        return failure
