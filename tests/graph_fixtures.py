"""Registries built straight from graph files, for tests below the database-backed loader.

Processes load graphs from the database (`keep_graphs_loaded`); tests that exercise
the runtime or the conversation layer on fixture graphs build the registry directly instead:
validate the directory, register every graph, and activate the highest version of each root
graph (what `rengine graph import --activate` does for a fresh database).
"""

from collections.abc import Sequence
from pathlib import Path

from engine.bootstrap import build_graph_validation_env
from engine.graph.extensions import GraphExtensionHook
from engine.graph.registry import GraphRegistry


def load_registry(
    directory: Path, *, extension_hooks: Sequence[GraphExtensionHook] = ()
) -> GraphRegistry:
    """Validate and register every graph under `directory`; raise if any is invalid."""
    registry = GraphRegistry()
    reports = registry.load_dir(
        directory, build_graph_validation_env(extension_hooks=extension_hooks)
    )
    broken = [report for report in reports if not report.is_valid]
    if broken:
        details = "; ".join(f"{r.location}: {d.render()}" for r in broken for d in r.errors[:3])
        raise ValueError(f"invalid graphs under {directory}: {details}")
    latest: dict[str, int] = {}
    for graph in registry.roots():
        latest[graph.id] = max(latest.get(graph.id, 0), graph.version)
    for graph_id, version in latest.items():
        registry.activate(f"{graph_id}@{version}")
    return registry
