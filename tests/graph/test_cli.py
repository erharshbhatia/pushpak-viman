"""`rengine graph validate`."""

import os
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from engine.bootstrap import cli_dependencies
from engine.entrypoints.cli import create_app
from tests.graph.conftest import EXAMPLES, RULES

HOOK = "tests.reserve.extension:install"
runner = CliRunner()


@pytest.fixture(autouse=True)
def _hermetic_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`cli_dependencies()` builds `Settings()`, which reads `RE_*` variables and a `.env` in the
    working directory; run from an empty directory with no `RE_*` variables so a developer's
    `.env` (e.g. `RE_TOOLS__EXTENSION_HOOKS`) cannot change what these tests validate."""
    for name in [key for key in os.environ if key.startswith("RE_")]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


def _validate(*args: str) -> tuple[int, str]:
    result = runner.invoke(create_app(cli_dependencies()), ["graph", "validate", *args])
    return result.exit_code, result.output


def test_validate_renew_reservation_prints_no_errors() -> None:
    code, output = _validate(str(EXAMPLES / "renew_reservation"), "-x", HOOK)

    assert code == 0, output
    assert "renew_reservation@1: OK (0 errors, 0 warnings)" in output
    assert " V0" not in output


def test_a_field_typo_prints_v005_with_its_line(tmp_path: Path) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(EXAMPLES, graphs)
    graph_file = graphs / "renew_reservation" / "graph.yaml"
    lines = graph_file.read_text().splitlines()
    line_no = next(i for i, text in enumerate(lines) if "  get_quote:" in text) + 3
    assert "ctx.account.account_id" in lines[line_no]
    lines[line_no] = lines[line_no].replace("ctx.account.account_id", "ctx.account.acount_id", 1)
    graph_file.write_text("\n".join(lines) + "\n")

    code, output = _validate(str(graphs / "renew_reservation"), "-x", HOOK)

    assert code == 1
    assert f"graph.yaml:{line_no + 1}:" in output
    assert "nodes.get_quote.calls.quote.input.account_id" in output
    assert "V005 error: ctx.account: reserve.Account has no field 'acount_id'" in output


def test_a_yaml_key_typo_prints_v001_with_its_line(tmp_path: Path) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(EXAMPLES, graphs)
    graph_file = graphs / "renew_reservation" / "graph.yaml"
    text = graph_file.read_text()
    graph_file.write_text(text.replace("    prompt: offer_new", "    promt: offer_new", 1))
    line_no = text[: text.index("    prompt: offer_new")].count("\n") + 1

    code, output = _validate(str(graphs / "renew_reservation"), "-x", HOOK)

    assert code == 1
    assert f"graph.yaml:{line_no}:5: nodes.offer_new.promt" in output
    assert "V001 error: unknown field 'promt'" in output


def test_uat_target_rejects_assumed_contracts() -> None:
    graph = str(RULES / "v014_assumed_contract_in_uat" / "main")
    local, _ = _validate(graph, "--env", "local", "-x", HOOK)
    code, output = _validate(graph, "--env", "uat", "-x", HOOK)

    assert local == 0
    assert code == 1
    assert "V014 error: tool 'reports.get_utilisation' is ASSUMED in 'uat'" in output


def test_without_connector_extensions_only_connector_tools_are_unknown() -> None:
    code, output = _validate(str(EXAMPLES / "renew_reservation"))

    assert code == 1
    assert "V007 error: unknown tool 'reservations.list_due'" in output
    assert "unknown tool 'engine." not in output  # built-in tools are always registered


def test_validate_dot_inside_a_graph_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(EXAMPLES / "renew_reservation")

    code, output = _validate(".", "-x", HOOK)

    assert code == 0, output
    assert "renew_reservation@1: OK" in output


def test_a_bad_extension_hook_exits_2_with_one_line() -> None:
    code, output = _validate(str(EXAMPLES / "renew_reservation"), "-x", "no.such.module:install")

    assert code == 2
    assert "cannot load extension hooks" in output


def test_duplicate_graph_ids_across_directories_are_reported(tmp_path: Path) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(EXAMPLES, graphs)
    shutil.copytree(graphs / "collect_feedback", graphs / "collect_feedback_copy")

    code, output = _validate(str(graphs), "-x", HOOK)

    assert code == 1
    assert "collect_feedback@1 is defined by more than one graph directory" in output


def test_missing_directory_exits_2(tmp_path: Path) -> None:
    code, _ = _validate(str(tmp_path / "nope"))

    assert code == 2
