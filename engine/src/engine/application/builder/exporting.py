"""Export a stored graph version as `graph.yaml` + `tests.yaml` text.

The stored spec is parsed and written back without its default values, so the file reads
like a hand-written one; importing the export yields the same checksum. YAML comments are not
preserved (the database never held them): keep rationale in `description`
fields. Writing the files is the caller's job (the CLI, or the builder API's download).
"""

from dataclasses import dataclass

from engine.application.builder.results import Missing
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import parse_graph_spec
from engine.graph.writer import dump_yaml
from engine.persistence.ports.uow import UnitOfWorkFactory


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedGraph:
    ref: str
    checksum: str
    graph_yaml: str
    tests_yaml: str | None
    """None when the version was stored without scenarios."""


@dataclass(frozen=True, slots=True)
class ExportRefused:
    """The stored spec no longer parses (a version written by an older engine)."""

    reason: str


class GraphExporter:
    def __init__(self, *, uow_factory: UnitOfWorkFactory, tenant_id: str) -> None:
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id

    async def export(self, ref: GraphRef) -> ExportedGraph | ExportRefused | Missing:
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, ref.id, ref.version)
        if row is None:
            return Missing(f"{ref} is not stored")
        spec = parse_graph_spec(row.spec, SourceMap.empty(f"db:{ref}"))
        if isinstance(spec, list):
            return ExportRefused(f"{ref}: the stored spec does not parse ({spec[0].message})")
        document = _readable(
            spec.model_dump(
                mode="json", by_alias=True, serialize_as_any=True, exclude_defaults=True
            )
        )
        header = (
            f"{ref} exported from the database (checksum {row.checksum[:12]}, "
            f"{row.status.value.lower()}, published by {row.published_by}).\n"
            "Comments are not preserved; keep rationale in `description` fields."
        )
        tests = (
            dump_yaml({"scenarios": list(row.scenarios)}, header=f"Scenarios of {ref}.")
            if row.scenarios
            else None
        )
        return ExportedGraph(
            ref=str(ref),
            checksum=row.checksum,
            graph_yaml=dump_yaml(document, header=header),
            tests_yaml=tests,
        )


def _readable(document: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Each node as authors write it: `type` first, `edges` last (order is not meaningful to
    the parser, so the checksum is unchanged)."""
    nodes = document.get("nodes")
    if isinstance(nodes, dict):
        document["nodes"] = {
            node_id: _node_order(node) if isinstance(node, dict) else node
            for node_id, node in nodes.items()
        }
    return document


def _node_order(node: dict[str, JsonValue]) -> dict[str, JsonValue]:
    ordered: dict[str, JsonValue] = {"type": node["type"]} if "type" in node else {}
    ordered.update((key, value) for key, value in node.items() if key not in ("type", "edges"))
    if "edges" in node:
        ordered["edges"] = node["edges"]
    return ordered
