"""`rengine sim run`: the command group is discovered through the entry point, runs a graph's
scenarios on the harness, prints the report and the model-use section, and exits 0/1/2."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.bootstrap import discover_cli_plugins
from engine.domain.values import JsonValue
from simulator.cli import create_sim_app, render_model_use
from simulator.harness import ModelUse

GRAPH = Path(__file__).parent / "graphs" / "sim_restart"
SUBGRAPH = Path(__file__).parent / "graphs" / "sim_sub"


def test_the_sim_group_is_published_to_rengine() -> None:
    names = [group.name for group in discover_cli_plugins()]

    assert "sim" in names


def test_run_prints_the_report_and_exits_zero_when_green() -> None:
    result = CliRunner().invoke(create_sim_app(), ["run", str(GRAPH), "--memory", "-s", "S1"])

    assert result.exit_code == 0, result.output
    assert "PASS  S1" in result.output
    assert "no scenario reached a model" in result.output


def test_standalone_scenarios_also_print_their_model_use() -> None:
    result = CliRunner().invoke(create_sim_app(), ["run", str(SUBGRAPH), "--memory"])

    assert result.exit_code == 0, result.output
    assert "T1 run 1: PASSED" in result.output
    assert "no scenario reached a model" in result.output


def test_run_exits_one_on_a_failed_scenario() -> None:
    result = CliRunner().invoke(create_sim_app(), ["run", str(GRAPH), "--memory", "-s", "S3"])

    assert result.exit_code == 1, result.output
    assert "FAIL  S3" in result.output
    assert "not on offer" in result.output


def test_usage_errors_exit_two(tmp_path: Path) -> None:
    runner = CliRunner()
    unknown = runner.invoke(create_sim_app(), ["run", str(GRAPH), "--memory", "-s", "NOPE"])
    missing = runner.invoke(create_sim_app(), ["run", str(tmp_path), "--memory"])

    assert unknown.exit_code == 2
    assert "unknown scenario id(s) NOPE" in unknown.output
    assert missing.exit_code == 2


def test_model_use_separates_blocked_scenarios() -> None:
    text = render_model_use(
        {"P1": ModelUse(blocked=True), "X4": ModelUse(calls=3), "E2": ModelUse()}
    )

    assert "P1: 0 model call(s) — blocked: GOOGLE_API_KEY not set" in text
    assert "X4: 3 model call(s)" in text
    assert "E2" not in text


@pytest.mark.parametrize(
    ("user", "expected_exit", "model_summary"),
    [
        ({"button": "yes"}, 0, "no scenario reached a model"),
        (
            "I have a completely different question",
            1,
            "STANDALONE: 0 model call(s) — blocked: GOOGLE_API_KEY not set",
        ),
    ],
)
def test_standalone_run_reports_model_use(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    user: JsonValue,
    expected_exit: int,
    model_summary: str,
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.delenv("RE_MODELS__GOOGLE_API_KEY", raising=False)
    shutil.copytree(Path(__file__).parents[3] / "config", tmp_path / "config")
    monkeypatch.chdir(tmp_path)
    graph = tmp_path / "sim_stars"
    graph.mkdir()
    source = Path(__file__).parents[1] / "checks" / "graphs" / "sim_stars" / "graph.yaml"
    shutil.copyfile(source, graph / "graph.yaml")
    (graph / "tests.yaml").write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "id": "STANDALONE",
                        "title": "Standalone model-use reporting",
                        "input": {},
                        "script": [{"user": user}],
                        "assert": {"outcome": "HAPPY"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(create_sim_app(), ["run", str(graph), "--memory", "--repeat", "2"])

    assert result.exit_code == expected_exit, result.output
    assert model_summary in result.output
    assert result.output.count("model use:") == 1
    if expected_exit:
        assert "no scenario reached a model" not in result.output
