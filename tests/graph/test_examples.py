"""The demo graphs, and the complete examples of docs/graph-format.md, validate and compile as
their authors wrote them."""

import re
import shutil
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from connectors_gpucloud.extension import install as install_gpucloud
from engine.bootstrap import build_graph_validation_env
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.spec.nodes.subgraph import SubgraphSpec
from engine.graph.validation import validate_path
from tests.conftest import REPO_ROOT
from tests.graph.conftest import EXAMPLES


def test_a_root_and_the_subgraphs_it_calls_validate_without_diagnostics(env: ValidationEnv) -> None:
    reports = {str(r.graph.ref): r for r in validate_path(EXAMPLES, env) if r.graph}

    for ref in ("renew_reservation@1", "identify_account@1", "collect_feedback@1"):
        diagnostics = reports[ref].diagnostics
        assert diagnostics == (), [d.render() for d in diagnostics]


def test_single_graph_dir_resolves_subgraphs_from_siblings(env: ValidationEnv) -> None:
    (report,) = validate_path(EXAMPLES / "renew_reservation", env)

    assert report.is_valid
    assert report.graph is not None
    assert report.graph.subgraph_refs() == {
        GraphRef("identify_account", 1),
        GraphRef("collect_feedback", 1),
    }


def test_compiled_edges_are_normalized_with_guards_first(env: ValidationEnv) -> None:
    (report,) = validate_path(EXAMPLES / "renew_reservation", env)
    assert report.graph is not None
    decide = report.graph.node("decide_lock")

    next_edge = decide.edges["next"]
    assert next_edge.targets == ("tell_locked", "clear_expired_lock", "init_attempts")
    assert [b.guard is not None for b in next_edge.branches] == [True, True, False]
    assert decide.edges["unknown"].targets == ("lock_unverified",)
    assert decide.expr("edges.next[0].when").source == "ctx.lock_decision.locked"


def test_compiled_nodes_keep_their_typed_spec_and_expressions(env: ValidationEnv) -> None:
    (report,) = validate_path(EXAMPLES / "renew_reservation", env)
    assert report.graph is not None
    identify = report.graph.node("identify")

    assert isinstance(identify.spec, SubgraphSpec)
    assert identify.node_type == "SUBGRAPH"
    assert identify.expr("input.purpose").source == "'RENEW_RESERVATION'"
    assert set(report.graph.node("request_renewal").exprs) >= {
        "input.account_id",
        "idempotency_key",
        "correlate.key",
    }
    assert report.graph.policies["lockout"].on_unknown is not None


# ---- the graph format reference ----

GRAPH_FORMAT = REPO_ROOT / "docs" / "graph-format.md"
SHIPPED_GRAPHS = REPO_ROOT / "graphs"
YAML_BLOCK = re.compile(r"^```yaml\n(.*?)^```", re.DOTALL | re.MULTILINE)
DOCUMENTED = ("check_capacity", "identify_account", "restart_instance")


def documented_graphs() -> dict[str, str]:
    """The complete graphs of the format reference, by graph id: the YAML blocks that have both
    a `graph` and a `nodes` section."""
    found: dict[str, str] = {}
    for block in YAML_BLOCK.findall(GRAPH_FORMAT.read_text(encoding="utf-8")):
        data = YAML(typ="safe").load(block)
        if {"graph", "nodes"} <= set(data):
            found[data["graph"]["id"]] = block
    return found


def test_the_format_reference_has_its_complete_examples() -> None:
    assert tuple(documented_graphs()) == DOCUMENTED


@pytest.mark.parametrize("graph_id", DOCUMENTED)
def test_a_documented_graph_validates_without_diagnostics(graph_id: str, tmp_path: Path) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(SHIPPED_GRAPHS, graphs)
    shutil.rmtree(graphs / graph_id, ignore_errors=True)
    (graphs / graph_id).mkdir()
    (graphs / graph_id / "graph.yaml").write_text(documented_graphs()[graph_id], encoding="utf-8")

    env = build_graph_validation_env(extension_hooks=[install_gpucloud])
    (report,) = validate_path(graphs / graph_id, env)

    assert report.is_valid
    assert report.diagnostics == (), [d.render() for d in report.diagnostics]


@pytest.mark.parametrize("graph_id", ["identify_account", "restart_instance"])
def test_a_documented_graph_is_the_shipped_one(graph_id: str) -> None:
    """Only the wording is shortened in the reference (English only)."""
    yaml = YAML(typ="safe")
    documented = yaml.load(documented_graphs()[graph_id])
    shipped = yaml.load((SHIPPED_GRAPHS / graph_id / "graph.yaml").read_text(encoding="utf-8"))

    wording = {"intents", "responses"}
    assert {k: v for k, v in documented.items() if k not in wording} == {
        k: v for k, v in shipped.items() if k not in wording
    }
    for response_id, response in shipped["responses"].items():
        assert documented["responses"][response_id]["text"] == {"en": response["text"]["en"]}
