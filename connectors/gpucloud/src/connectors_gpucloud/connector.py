"""The Akasha Compute connector: every operation behind one `Connector` class.

`build_connector(settings)` wires the HTTP client; pass `transport` to talk to an in-process
mock (`httpx.ASGITransport(app=mock_gpucloud.app.create_app(...))`).
"""

import httpx

from connectors_gpucloud.client import HttpSupportApi
from connectors_gpucloud.operations.accounts import AccountOperations
from connectors_gpucloud.operations.billing import BillingOperations
from connectors_gpucloud.operations.capacity import CapacityOperations
from connectors_gpucloud.operations.incidents import IncidentOperations
from connectors_gpucloud.operations.instances import InstanceOperations
from connectors_gpucloud.operations.knowledge import KnowledgeOperations
from connectors_gpucloud.operations.restarts import RestartOperations
from connectors_gpucloud.operations.support import SupportOperations
from connectors_gpucloud.settings import GpuCloudSettings
from engine.tools.catalog import ConnectorDeps
from engine.tools.endpoints import endpoint_origin
from engine.tools.sdk import Connector, ConnectorDescription, HealthOutcome, health_check

PACKAGE = "gpucloud"
TITLE = "Akasha Compute support API"


class GpuCloudConnector(
    AccountOperations,
    InstanceOperations,
    RestartOperations,
    IncidentOperations,
    BillingOperations,
    CapacityOperations,
    KnowledgeOperations,
    SupportOperations,
    Connector,
):
    package = PACKAGE

    def __init__(self, api: HttpSupportApi, *, description: ConnectorDescription) -> None:
        super().__init__(api)
        self._http_api = api
        self._description = description

    async def aclose(self) -> None:
        await self._http_api.aclose()

    def connection_description(self) -> ConnectorDescription:
        return self._description

    @health_check("gpucloud.reachability", timeout_s=2.0)
    async def reachability(self) -> HealthOutcome:
        return await self._http_api.ping()


def build_connector(
    settings: GpuCloudSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> GpuCloudConnector:
    client = httpx.AsyncClient(
        base_url=str(settings.base_url),
        transport=transport,
        # The gateway bounds each operation; only connecting has its own limit here.
        timeout=httpx.Timeout(None, connect=settings.connect_timeout_s),
    )
    return GpuCloudConnector(
        HttpSupportApi(client, api_token=settings.api_token),
        description=ConnectorDescription(
            title=TITLE,
            environment=settings.reported_environment(),
            endpoint=endpoint_origin(str(settings.base_url)),
            credentials_configured=bool(settings.api_token.get_secret_value().strip()),
        ),
    )


def from_settings(_: ConnectorDeps) -> GpuCloudConnector:
    """Factory for `RE_TOOLS__CONNECTORS` (reads `GpuCloudSettings` from the environment)."""
    return build_connector(GpuCloudSettings())
