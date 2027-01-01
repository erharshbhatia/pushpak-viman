"""Every scenario of `graphs/` that needs no model, as `rengine sim run --memory` runs it.
`diagnose_gpu_issue` investigates with a model: see `test_diagnose_agent.py`."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from simulator.cli import create_sim_app
from tests.conftest import REPO_ROOT

NEEDS_A_MODEL = {"diagnose_gpu_issue"}
GRAPHS = sorted(p.parent for p in (REPO_ROOT / "graphs").glob("*/graph.yaml"))


def test_every_graph_has_scenarios() -> None:
    assert GRAPHS
    assert [g.name for g in GRAPHS if not (g / "tests.yaml").exists()] == []


@pytest.mark.parametrize(
    "graph", [g for g in GRAPHS if g.name not in NEEDS_A_MODEL], ids=lambda g: g.name
)
def test_the_scenarios_pass_without_a_model(graph: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "")

    result = CliRunner().invoke(create_sim_app(), ["run", str(graph), "--memory"])

    assert result.exit_code == 0, result.output
    assert "no scenario reached a model" in result.output
