"""`incidents.*`: problems that affect a whole region."""

from connectors_gpucloud.declare import INCIDENTS, PUBLIC, read_operation
from connectors_gpucloud.models import ActiveIncidentsRequest, Incident
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class IncidentOperations(ApiOperations):
    @read_operation(
        "incidents.list_active",
        request=ActiveIncidentsRequest,
        response=list[Incident],
        freshness=Freshness.NEAR,
        title="List active incidents",
        description="Known incidents that are still open, in one region or in all of them, with "
        "the affected GPU types and the time of the next update. Use it to tell a problem of the "
        "data centre from a problem of one instance.",
        group=INCIDENTS,
        identity_inputs=PUBLIC,
    )
    async def list_active_incidents(
        self, request: ActiveIncidentsRequest, _: OperationContext
    ) -> OperationOutcome:
        return await self._api.read("/v1/incidents", query(request))
