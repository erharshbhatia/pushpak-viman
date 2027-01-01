"""GraphRegistry: lookup by id@version, immutable versions, the active map, atomic swaps."""

import dataclasses
import shutil
from pathlib import Path

import pytest

from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry, GraphVersionConflict, UnknownGraph
from tests.graph.conftest import EXAMPLES, RULES


def test_load_dir_registers_valid_graphs(env: ValidationEnv) -> None:
    registry = GraphRegistry()

    reports = registry.load_dir(EXAMPLES, env)

    assert all(r.is_valid for r in reports)
    assert [str(ref) for ref in registry.refs()] == [
        "check_hardware@1",
        "check_job_settings@1",
        "collect_feedback@1",
        "emergency@1",
        "handoff@1",
        "identify_account@1",
        "investigate_slow_job@1",
        "open_ticket@1",
        "renew_reservation@1",
        "satisfaction_check@1",
    ]
    assert registry.require("renew_reservation@1").is_root
    assert registry.get(GraphRef("identify_account", 1)) is not None
    assert [g.id for g in registry.roots()] == [
        "emergency",
        "investigate_slow_job",
        "renew_reservation",
    ]
    assert len(registry) == 10


def test_invalid_graphs_are_reported_not_registered(env: ValidationEnv) -> None:
    registry = GraphRegistry()

    reports = registry.load_dir(RULES / "v002_dangling_edge", env)

    assert [r.is_valid for r in reports] == [False]
    assert len(registry) == 0


def test_lookup_of_unknown_or_malformed_refs(env: ValidationEnv) -> None:
    registry = GraphRegistry()

    assert registry.get("nope@1") is None
    assert registry.get("not-a-ref") is None
    with pytest.raises(UnknownGraph):
        registry.require("nope@1")


def test_published_version_is_immutable(env: ValidationEnv) -> None:
    registry = GraphRegistry()
    registry.load_dir(EXAMPLES, env)
    original = registry.require("collect_feedback@1")
    changed_spec = original.spec.model_copy(update={"entry": "elsewhere"})

    registry.register(original)
    with pytest.raises(GraphVersionConflict):
        registry.register(dataclasses.replace(original, spec=changed_spec))


def test_a_graph_whose_subgraph_is_invalid_is_not_registered(
    tmp_path: Path, env: ValidationEnv
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(EXAMPLES, graphs)
    feedback = graphs / "collect_feedback" / "graph.yaml"
    feedback.write_text(feedback.read_text().replace("outcome: DONE", "outcome: OTHER"))

    reports = GraphRegistry().load_dir(graphs, env)
    registry = GraphRegistry()
    registry.load_dir(graphs, env)

    validity = {str(r.graph.ref): r.is_valid for r in reports if r.graph}
    assert [ref for ref, valid in validity.items() if not valid] == ["collect_feedback@1"]
    left_out = {"renew_reservation@1", "collect_feedback@1"}  # the caller, and what it calls
    assert {str(ref) for ref in registry.refs()} == set(validity) - left_out


def _examples(env: ValidationEnv) -> GraphRegistry:
    registry = GraphRegistry()
    registry.load_dir(EXAMPLES, env)
    return registry


def test_a_new_registry_has_no_active_versions(env: ValidationEnv) -> None:
    registry = _examples(env)

    assert registry.active("renew_reservation") is None
    assert registry.active_roots() == []


def test_activate_names_the_root_version_routing_offers(env: ValidationEnv) -> None:
    registry = _examples(env)
    root = registry.require("renew_reservation@1")
    newer = dataclasses.replace(
        root,
        ref=GraphRef("renew_reservation", 2),
        spec=root.spec.model_copy(
            update={"graph": root.spec.graph.model_copy(update={"version": 2})}
        ),
    )
    registry.register(newer)

    registry.activate("renew_reservation@1")

    assert registry.active("renew_reservation") == GraphRef("renew_reservation", 1)
    assert [g.ref for g in registry.active_roots()] == [GraphRef("renew_reservation", 1)]
    assert len(registry.roots()) == 4  # every version stays resolvable


def test_subgraphs_cannot_be_activated(env: ValidationEnv) -> None:
    registry = _examples(env)

    with pytest.raises(ValueError, match="subgraph"):
        registry.activate("collect_feedback@1")
    with pytest.raises(UnknownGraph):
        registry.activate("nope@1")


def test_install_replaces_the_view_in_one_step_and_bumps_the_generation(
    env: ValidationEnv,
) -> None:
    registry = _examples(env)
    before = registry.snapshot
    graphs = dict(before.graphs)

    registry.install(graphs, {"renew_reservation": GraphRef("renew_reservation", 1)})

    assert registry.generation == before.generation + 1
    assert registry.active("renew_reservation") == GraphRef("renew_reservation", 1)
    assert before.active == {}  # an old snapshot a reader holds never changes


def test_install_refuses_changed_content_missing_graphs_and_unknown_active_versions(
    env: ValidationEnv,
) -> None:
    registry = _examples(env)
    graphs = dict(registry.snapshot.graphs)
    original = graphs[GraphRef("collect_feedback", 1)]
    changed = dataclasses.replace(
        original, spec=original.spec.model_copy(update={"entry": "elsewhere"})
    )
    generation = registry.generation

    with pytest.raises(GraphVersionConflict):
        registry.install({**graphs, original.ref: changed}, {})
    with pytest.raises(GraphVersionConflict):
        registry.install({k: v for k, v in graphs.items() if k != original.ref}, {})
    with pytest.raises(UnknownGraph):
        registry.install(graphs, {"nope": GraphRef("nope", 1)})
    assert registry.generation == generation
