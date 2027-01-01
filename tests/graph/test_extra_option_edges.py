"""V016: an extra option of a `CHOOSE` is a button the customer can press, so it needs its exit."""

from pathlib import Path

import pytest

from connectors_gpucloud.extension import install
from engine.bootstrap import build_graph_validation_env
from engine.graph.registry import GraphRegistry
from tests.conftest import REPO_ROOT

EXIT = "option.skip: done, "


@pytest.mark.parametrize("has_exit", [True, False])
def test_an_extra_option_without_its_exit_is_an_error(tmp_path: Path, has_exit: bool) -> None:
    text = (REPO_ROOT / "graphs" / "collect_feedback" / "graph.yaml").read_text()
    assert EXIT in text
    (tmp_path / "collect_feedback").mkdir()
    (tmp_path / "collect_feedback" / "graph.yaml").write_text(
        text if has_exit else text.replace(EXIT, "")
    )

    (report,) = GraphRegistry().load_dir(
        tmp_path, build_graph_validation_env(extension_hooks=[install])
    )

    found = [(d.code, d.yaml_path, d.severity.value) for d in report.diagnostics]
    missing = ("V016", "nodes.ask_rating.edges.option.skip", "error")
    assert found == ([] if has_exit else [missing])
    if not has_exit:
        assert report.diagnostics[0].hint == "the customer can choose 'skip': say where it leads"
