from engine.tools.errors import ToolErrorCategory
from engine.tools.results import CallScope
from simulator.harness.faults import VisitFaults
from simulator.spec import FaultSpec


def test_scoped_fault_repetitions_are_counted_without_allocating_per_call() -> None:
    faults = VisitFaults()
    scope = CallScope(node_id="read")
    assert faults.arm(FaultSpec(tool="test.op", kind="error", node="read", times=2)) is None
    assert faults.arm(FaultSpec(tool="test.op", kind="error", node="read", times=10**30)) is None
    for _ in range(3):
        result = faults.take("test.op", scope, reconciling=False)
        assert result is not None
        assert result.category is ToolErrorCategory.TRANSIENT
    assert faults.take("test.op", CallScope(node_id="other"), reconciling=False) is None
