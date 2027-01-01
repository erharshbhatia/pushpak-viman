"""`/v1/builder/graphs/*`: stored versions, usage, callers of a subgraph version, the
active pointer (set it, or remove it to take a graph offline), retire, the audit
trail, export (`UsageService`, `GraphLifecycle`, `GraphExporter`)."""

from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from fastapi.responses import PlainTextResponse

from engine.application.builder.exporting import ExportRefused
from engine.application.builder.results import Missing, Refused
from engine.entrypoints.api.builder.common import (
    BAD,
    DEFAULT_ACTOR,
    DEFAULT_PAGE,
    MISSING,
    WRITE,
    Actor,
    BuilderServices,
    GraphId,
    Limit,
    PageCursor,
    Version,
    not_found,
    page_cursor,
    page_token,
)
from engine.entrypoints.api.builder.models import (
    ActivatedOut,
    ActivateRequest,
    CallersOut,
    DeactivatedOut,
    EventOut,
    EventPage,
    GraphOverviewOut,
    GraphVersionOut,
    RetiredOut,
    RetireRequest,
    UsageOut,
)
from engine.entrypoints.api.problems import (
    BAD_REQUEST,
    failure,
    problem,
)
from engine.graph.compiled import GraphRef


def add_graph_routes(router: APIRouter, services: BuilderServices) -> None:
    usage, lifecycle = services.usage, services.lifecycle

    @router.get("/graphs", summary="Stored and draft-only graph ids", responses=BAD)
    async def list_graphs() -> list[GraphOverviewOut]:
        return [GraphOverviewOut.model_validate(g) for g in await usage.list_graphs()]

    @router.get(
        "/graphs/{graph_id}/versions/{version}",
        summary="One stored version",
        response_model=GraphVersionOut,
        responses=MISSING,
    )
    async def get_version(graph_id: GraphId, version: Version) -> GraphVersionOut | Response:
        row = await usage.version(graph_id, version)
        if isinstance(row, Missing):
            return failure(row)
        return GraphVersionOut.model_validate(row)

    @router.get(
        "/graphs/{graph_id}/versions/{version}/usage",
        summary="Open traversals pinned to a version",
        response_model=UsageOut,
        responses=MISSING,
    )
    async def version_usage(graph_id: GraphId, version: Version) -> UsageOut | Response:
        found = await usage.usage(graph_id, version)
        if isinstance(found, Missing):
            return failure(found)
        return UsageOut.model_validate(found)

    @router.get(
        "/graphs/{graph_id}/versions/{version}/callers",
        summary="Stored versions and drafts that pin a subgraph version",
        response_model=CallersOut,
        responses=MISSING,
    )
    async def version_callers(graph_id: GraphId, version: Version) -> CallersOut | Response:
        found = await usage.callers(graph_id, version)
        if isinstance(found, Missing):
            return failure(found)
        return CallersOut.model_validate(found)

    @router.put(
        "/graphs/{graph_id}/active",
        summary="Activate or roll back a root graph version",
        response_model=ActivatedOut,
        responses=WRITE,
    )
    async def activate(
        graph_id: GraphId, body: ActivateRequest, actor: Actor = DEFAULT_ACTOR
    ) -> ActivatedOut | Response:
        result = await lifecycle.activate(GraphRef(graph_id, body.version), actor=actor)
        if isinstance(result, Refused | Missing):
            return failure(result)
        return ActivatedOut.model_validate(result)

    @router.delete(
        "/graphs/{graph_id}/active",
        summary="Take a root graph offline: remove its active version",
        response_model=DeactivatedOut,
        responses=WRITE,
    )
    async def deactivate(
        graph_id: GraphId, actor: Actor = DEFAULT_ACTOR
    ) -> DeactivatedOut | Response:
        result = await lifecycle.deactivate(graph_id, actor=actor)
        if isinstance(result, Refused | Missing):
            return failure(result)
        return DeactivatedOut.model_validate(result)

    @router.post(
        "/graphs/{graph_id}/versions/{version}/retire",
        summary='Retire a version (not the active one); body `{"confirm": true}`',
        response_model=RetiredOut,
        responses=WRITE,
    )
    async def retire(
        graph_id: GraphId,
        version: Version,
        body: RetireRequest,
        actor: Actor = DEFAULT_ACTOR,
    ) -> RetiredOut | Response:
        result = await lifecycle.retire(GraphRef(graph_id, version), actor=actor)
        if isinstance(result, Refused | Missing):
            return failure(result)
        return RetiredOut.model_validate(result)

    @router.get(
        "/graphs/{graph_id}/events",
        summary="Audit trail, newest first",
        response_model=EventPage,
        responses=BAD,
    )
    async def events(
        graph_id: GraphId, limit: Limit = DEFAULT_PAGE, cursor: PageCursor = None
    ) -> EventPage | Response:
        try:
            page = await usage.events(graph_id, limit=limit, after=page_cursor(cursor))
        except ValueError:  # the repository could not read the token back
            return problem(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "cursor is not one this API returned",
                code=BAD_REQUEST,
            )
        return EventPage(
            items=[EventOut.model_validate(event) for event in page.items],
            next_cursor=page_token(page.next_cursor),
        )

    @router.get(
        "/graphs/{graph_id}/versions/{version}/export",
        summary="A stored version as YAML (graph.yaml, or tests.yaml with file=tests)",
        response_class=PlainTextResponse,
        responses={200: {"content": {"application/yaml": {}}}, **MISSING},
    )
    async def export(
        graph_id: GraphId,
        version: Version,
        file: Annotated[Literal["graph", "tests"], Query()] = "graph",
    ) -> Response:
        exported = await services.exporter.export(GraphRef(graph_id, version))
        if isinstance(exported, Missing):
            return failure(exported)
        if isinstance(exported, ExportRefused):
            return failure(Refused(exported.reason))
        text = exported.graph_yaml if file == "graph" else exported.tests_yaml
        if text is None:
            return not_found(f"{exported.ref} was stored without scenarios")
        return PlainTextResponse(
            text,
            media_type="application/yaml",
            headers={"Content-Disposition": f'attachment; filename="{file}.yaml"'},
        )
