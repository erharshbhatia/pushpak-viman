"""Which `CONFIRM` gates a write: its `yes` edge reaches an `ACT` that requires
confirmation without passing another `CONFIRM`'s `yes` edge (the guard V009 checks)."""

import pytest

from engine.graph.analysis.confirmation import confirmation_gates_write
from tests.conftest import DEMO_GRAPHS
from tests.graph_fixtures import load_registry
from tests.reserve.extension import install


@pytest.mark.parametrize(
    ("graph", "node", "gates"),
    [
        ("renew_reservation", "confirm_renewal", True),
        ("renew_reservation", "retry_request_confirm", True),
        ("renew_reservation", "another_one", False),
        ("open_ticket", "confirm_ticket", True),
        ("investigate_slow_job", "ask_changed", False),
        # Not a confirmation, or not a node of the graph: treated as gating (the safe side).
        ("renew_reservation", "pick_channel", True),
        ("renew_reservation", "no_such_node", True),
    ],
)
def test_a_confirmation_gates_a_write_only_before_a_confirmed_act(
    graph: str, node: str, gates: bool
) -> None:
    registry = load_registry(DEMO_GRAPHS, extension_hooks=[install])
    compiled = next(g for g in registry if g.id == graph)
    assert confirmation_gates_write(compiled, node) is gates
