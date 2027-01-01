"""`/v1/builder/catalog/*`: what a graph may use (`CatalogService`)."""

from typing import Annotated

from fastapi import APIRouter, Path, Response

from engine.entrypoints.api.builder.common import (
    BAD,
    MISSING,
    BuilderServices,
    not_found,
)
from engine.entrypoints.api.builder.models import (
    EnumsOut,
    EventSourceOut,
    FunctionOut,
    JsonObject,
    NamedTypeOut,
    NodeTypeOut,
    SubgraphOut,
    TeamOut,
    ToolOut,
)


def add_catalog_routes(router: APIRouter, services: BuilderServices) -> None:
    catalog = services.catalog

    @router.get("/catalog/node-types", summary="Node types for the palette", responses=BAD)
    async def node_types() -> list[NodeTypeOut]:
        return [NodeTypeOut.model_validate(info) for info in catalog.node_types()]

    @router.get(
        "/catalog/node-types/{node_type}/schema",
        summary="JSON Schema of one node type's form",
        response_model=JsonObject,
        responses=MISSING,
    )
    async def node_type_schema(
        node_type: Annotated[str, Path(max_length=64)],
    ) -> JsonObject | Response:
        schema = catalog.node_type_schema(node_type)
        if schema is None:
            return not_found(f"unknown node type {node_type!r}")
        return schema

    @router.get("/catalog/graph-schema", summary="JSON Schema of a graph document", responses=BAD)
    async def graph_schema() -> JsonObject:
        return catalog.graph_schema()

    @router.get("/catalog/tools", summary="Tool operations and readiness", responses=BAD)
    async def tools() -> list[ToolOut]:
        return [ToolOut.model_validate(info) for info in catalog.tools()]

    @router.get("/catalog/types", summary="Named types and their fields", responses=BAD)
    async def types() -> list[NamedTypeOut]:
        return [NamedTypeOut.model_validate(info) for info in catalog.types()]

    @router.get("/catalog/functions", summary="Expression functions", responses=BAD)
    async def functions() -> list[FunctionOut]:
        return [FunctionOut.model_validate(info) for info in catalog.functions()]

    @router.get("/catalog/filters", summary="Template filters", responses=BAD)
    async def filters() -> list[str]:
        return list(catalog.filters())

    @router.get(
        "/catalog/subgraphs", summary="Published subgraph versions and interfaces", responses=BAD
    )
    async def subgraphs() -> list[SubgraphOut]:
        return [SubgraphOut.model_validate(info) for info in await catalog.subgraphs()]

    @router.get("/catalog/event-sources", summary="Event sources for WAIT_EVENT", responses=BAD)
    async def event_sources() -> list[EventSourceOut]:
        return [EventSourceOut.model_validate(info) for info in catalog.event_sources()]

    @router.get("/catalog/enums", summary="Enumerations a form offers", responses=BAD)
    async def enums() -> EnumsOut:
        return EnumsOut.model_validate(catalog.enums())

    @router.get(
        "/catalog/teams", summary="Hand-off teams (queues) a HANDOFF may send to", responses=BAD
    )
    async def teams() -> list[TeamOut]:
        return [TeamOut.model_validate(info) for info in catalog.teams()]
