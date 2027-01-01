"""`/v1/builder/connections*`: installed connectors, what they offer, which graphs use them,
and a reachability probe (`ConnectionsService`). Never a secret in an answer."""

from typing import Annotated

from fastapi import APIRouter, Path, Response

from engine.application.builder.results import Missing
from engine.entrypoints.api.builder.common import BAD, WRITE, BuilderServices
from engine.entrypoints.api.builder.models import ConnectionsOut, ProbeOut, ProbeRequest
from engine.entrypoints.api.problems import failure

type ConnectorId = Annotated[str, Path(min_length=1, max_length=64)]


def add_connection_routes(router: APIRouter, services: BuilderServices) -> None:
    connections = services.connections

    @router.get("/connections", summary="Installed connectors and who uses them", responses=BAD)
    async def list_connections() -> ConnectionsOut:
        return ConnectionsOut.model_validate(await connections.overview())

    @router.post(
        "/connections/{connector_id}/probe",
        summary="Run a connector's health check (READ, side-effect free); body `{}`",
        response_model=ProbeOut,
        responses=WRITE,
    )
    async def probe(connector_id: ConnectorId, body: ProbeRequest) -> ProbeOut | Response:
        result = await connections.probe(connector_id)
        if isinstance(result, Missing):
            return failure(result)
        return ProbeOut.model_validate(result)
