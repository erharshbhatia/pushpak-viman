"""Rebuild the unit-test fixtures from their YAML sources, with the engine's own code.

    npm run build:fixtures        (uv run --project .. python scripts/build-fixtures.py)
    npm run regenerate            (this, then the API types)

Sources (edit these): `tests/fixtures/engine/` (graphs, tests, event sources, teams) and
`tests/fixtures/audit/maintenance_wait/`. Written from them, never by hand:

- `graphs/<id>@<version>.json`: each graph as a published version stores it
- `catalog.json`, `editor-catalog.json`, `help-catalog.json`: what `/v1/builder/catalog/*` serves
- `demo/<id>@<version>.json`: the repo's own demo graphs (`../graphs`), stored the same way
- `audit/maintenance_wait.json`: the reading fixture
- `engine/codes.json`: every refusal, problem and validation code the engine has

No server or database is needed: the graphs are validated and compiled in this process.
"""

import json
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

UI = Path(__file__).resolve().parent.parent
REPO = Path(os.environ.get("ENGINE_DIR") or UI.parent)
FIXTURES = UI / "tests" / "fixtures"
SOURCES = FIXTURES / "engine"
AUDIT = FIXTURES / "audit"
sys.path.insert(0, str(SOURCES))

import fixture_connector  # noqa: E402

from connectors_gpucloud.extension import install as install_gpucloud  # noqa: E402
from engine.application.builder.catalog import CatalogService, _spec_fields  # noqa: E402
from engine.application.builder.catalog_views import SubgraphInfo  # noqa: E402
from engine.application.builder.teams import load_teams  # noqa: E402
from engine.bootstrap import (  # noqa: E402
    build_graph_validation_env,
    graph_extensions,
    runnable_node_types,
)
from engine.entrypoints.api.builder import models as api  # noqa: E402
from engine.events.sources import load_event_sources  # noqa: E402
from engine.graph.registry import GraphRegistry  # noqa: E402
from engine.runtime.graphs import spec_document  # noqa: E402

HOOKS = (install_gpucloud, fixture_connector.install)


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load(directory: Path) -> GraphRegistry:
    """The graphs of `directory`, compiled; exits with the problems when one is not valid."""
    registry = GraphRegistry()
    reports = registry.load_dir(directory, build_graph_validation_env(extension_hooks=HOOKS))
    broken = [report for report in reports if not report.is_valid]
    if broken:
        sys.exit("\n".join(f"{r.location}: {d}" for r in broken for d in r.diagnostics))
    return registry


def stored(graph: Any) -> dict[str, object]:
    return {
        "graph_id": graph.id,
        "version": graph.version,
        "kind": graph.spec.graph.kind,
        "spec": spec_document(graph.spec),
        "layout": None,
    }


def dump(model: type, items: Iterable[object]) -> list[object]:
    return [model.model_validate(item).model_dump(mode="json") for item in items]


def subgraphs(registry: GraphRegistry) -> list[object]:
    """As `CatalogService.subgraphs` does, without the store it asks for the published ones."""
    infos = []
    for ref in sorted(registry.refs()):
        graph = registry.require(ref)
        interface = graph.spec.interface
        if graph.is_root or interface is None:
            continue
        infos.append(
            SubgraphInfo(
                ref=str(ref),
                graph_id=ref.id,
                version=ref.version,
                title=graph.spec.graph.title,
                description=graph.spec.graph.description,
                inputs=_spec_fields(interface.inputs),
                outputs=_spec_fields(interface.outputs),
                outcomes=tuple(interface.outcomes),
            )
        )
    return dump(api.SubgraphOut, infos)


def codes() -> dict[str, list[str]]:
    engine = REPO / "engine" / "src" / "engine"
    results = (engine / "application/builder/results.py").read_text()
    refusals = results[results.index("class RefusalCode") : results.index("@dataclass")]
    problems = (engine / "entrypoints/api/problems.py").read_text()
    validation = {
        code
        for file in engine.rglob("*.py")
        for code in re.findall(r"[\"']([VB]\d{3})[\"']", file.read_text())
    }
    checker = (REPO / "simulator/src/simulator/checker.py").read_text()
    validation |= set(re.findall(r'^SCENARIO_CODE = "([A-Z_]+)"$', checker, re.M))
    found = {
        "refusal": re.findall(r'^ {4}[A-Z_]+ = "([A-Z_]+)"$', refusals, re.M),
        "problem": re.findall(r'^[A-Z_]+ = "([A-Z_]+)"$', problems, re.M),
        "validation": sorted(validation),
    }
    if not all(found.values()):
        sys.exit("no codes found: the engine files moved; update this script")
    return found


def write_demo() -> int:
    """The demo graphs as they are now. One being edited may not validate: its file is kept."""
    registry = GraphRegistry()
    env = build_graph_validation_env(extension_hooks=HOOKS)
    reports = registry.load_dir(REPO / "graphs", env)
    broken = {Path(r.location).parent.name for r in reports if not r.is_valid}
    for name in sorted(broken):
        print(f"kept the last demo/{name}: graphs/{name} does not validate now")
    for file in (FIXTURES / "demo").glob("*.json"):
        if file.stem.split("@")[0] not in broken:
            file.unlink()
    for graph in registry:
        write(FIXTURES / "demo" / f"{graph.id}@{graph.version}.json", stored(graph))
    return len(list(registry))


def main() -> None:
    registry = load(SOURCES / "graphs")
    for file in (FIXTURES / "graphs").glob("*.json"):
        file.unlink()
    for graph in registry:
        write(FIXTURES / "graphs" / f"{graph.id}@{graph.version}.json", stored(graph))
    demo = write_demo()
    for graph in load(AUDIT):
        write(AUDIT / f"{graph.id}.json", stored(graph))

    catalog = CatalogService(
        extensions=graph_extensions(HOOKS),
        registry=registry,
        event_sources=load_event_sources(SOURCES / "event_sources.yaml", {}),
        teams=load_teams(SOURCES / "teams.yaml"),
        runnable_node_types=runnable_node_types(),
        uow_factory=None,  # type: ignore[arg-type]  # only `subgraphs()` reads the store
        tenant_id="fixtures",
    )
    types = catalog.node_types()
    parts = subgraphs(registry)
    write(
        FIXTURES / "catalog.json",
        {
            "nodeTypes": dump(api.NodeTypeOut, types),
            "schemas": {info.type: catalog.node_type_schema(info.type) for info in types},
            "subgraphs": parts,
        },
    )
    write(
        FIXTURES / "editor-catalog.json",
        {
            "enums": api.EnumsOut.model_validate(catalog.enums()).model_dump(mode="json"),
            "eventSources": dump(api.EventSourceOut, catalog.event_sources()),
            "functions": dump(api.FunctionOut, catalog.functions()),
            "subgraphs": parts,
            "tools": dump(api.ToolOut, catalog.tools()),
            "types": dump(api.NamedTypeOut, catalog.types()),
            "teams": dump(api.TeamOut, catalog.teams()),
        },
    )
    write(
        FIXTURES / "help-catalog.json",
        {"graphSchema": catalog.graph_schema(), "filters": list(catalog.filters())},
    )
    write(SOURCES / "codes.json", codes())
    print(
        f"wrote {len(registry)} test graphs, {demo} demo graphs, "
        f"the catalogs and the codes to {FIXTURES}"
    )


main()
