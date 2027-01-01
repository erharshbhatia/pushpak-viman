"""Planned paths and observations exposed to the builder."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from engine.application.builder.results import Missing, Refused
from engine.entrypoints.api.builder.common import MISSING, BuilderServices, GraphId, Version
from engine.entrypoints.api.builder.models import CoverageOut, PathOut, PathsQuery
from engine.entrypoints.api.problems import failure


def add_coverage_routes(router: APIRouter, services: BuilderServices) -> None:
    coverage = services.coverage

    @router.get(
        "/drafts/{graph_id}/paths",
        response_model=list[PathOut],
        responses={
            **MISSING,
            200: {"headers": {"X-Paths-Truncated": {"schema": {"type": "boolean"}}}},
        },
    )
    async def draft_paths(
        graph_id: GraphId,
        response: Response,
        query: Annotated[PathsQuery, Query()],
    ) -> list[PathOut] | Response:
        result = await coverage.paths(
            graph_id, query.criterion, k=query.k, max_paths=query.max_paths
        )
        if isinstance(result, (Missing, Refused)):
            return failure(result)
        paths, truncated = result
        response.headers["X-Paths-Truncated"] = str(truncated).lower()
        return [PathOut.model_validate(path) for path in paths]

    @router.get("/drafts/{graph_id}/coverage", response_model=CoverageOut, responses=MISSING)
    async def draft_coverage(graph_id: GraphId) -> CoverageOut | Response:
        result = await coverage.draft_coverage(graph_id)
        return (
            failure(result)
            if isinstance(result, (Missing, Refused))
            else CoverageOut.model_validate(result)
        )

    @router.get(
        "/graphs/{graph_id}/versions/{version}/coverage",
        response_model=CoverageOut,
        responses=MISSING,
    )
    async def version_coverage(graph_id: GraphId, version: Version) -> CoverageOut | Response:
        result = await coverage.version_coverage(graph_id, version)
        return (
            failure(result)
            if isinstance(result, (Missing, Refused))
            else CoverageOut.model_validate(result)
        )
