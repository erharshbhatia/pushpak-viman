"""An agent bound to one account cannot reach another's records through the demo connector."""

from collections.abc import AsyncIterator, Iterable, Mapping

import httpx
import pytest

from connectors_gpucloud.connector import GpuCloudConnector, build_connector
from connectors_gpucloud.settings import GpuCloudSettings
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.graph.tools import OpClass, TargetEnvironment
from engine.models.toolset import AgentToolFailure
from engine.tools.agent_toolset import GatewayToolset, gateway_toolset
from engine.tools.errors import ToolErrorCategory
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope, Failure, Success
from engine.tools.scoped import ScopedTools
from mock_gpucloud.app import create_app
from mock_gpucloud.config import MockSettings
from tests.nodes.support import TRAVERSAL

OWN, FOREIGN = "AK-1001", "AK-1003"
FOREIGN_INSTANCE = "gpu-meg-01"
OWN_CALLER, FOREIGN_CALLER = "5550100001", "5550100003"
READS = {
    spec.name: spec for spec in GpuCloudConnector.operation_specs() if spec.op_class is OpClass.READ
}


@pytest.fixture
async def gateway(frozen_clock: FrozenClock) -> AsyncIterator[ToolGateway]:
    settings = MockSettings(
        _env_file=None, scenarios=["all"], restart_finishes_after_s=None, timeout_hang_s=0
    )
    transport = httpx.ASGITransport(app=create_app(settings, clock=frozen_clock))
    connector = build_connector(GpuCloudSettings(_env_file=None), transport=transport)
    yield ToolGateway([connector], clock=frozen_clock, target=TargetEnvironment.LOCAL)
    await connector.aclose()


def test_every_read_of_a_customers_data_says_whose() -> None:
    declared = {name: spec.identity_inputs for name, spec in READS.items() if spec.identity_inputs}

    assert declared == {
        "accounts.find": ("identifier",),
        "billing.get_usage_summary": ("account_id",),
        "instances.get_health": ("account_id",),
        "instances.get_operation": ("account_id",),
        "instances.list": ("account_id",),
        "instances.list_events": ("account_id",),
        "quotas.list": ("account_id",),
        "tickets.get": ("account_id",),
    }
    # The rest answer the same for everyone.
    assert set(READS) - set(declared) == {
        "capacity.list",
        "incidents.list_active",
        "knowledge.search",
    }


async def _records_of_foreign(gateway: ToolGateway) -> Mapping[str, Mapping[str, object]]:
    """A record of each kind that belongs to the other account, per read that takes its ID."""
    about = {"account_id": FOREIGN, "instance_id": FOREIGN_INSTANCE}
    restarted = await gateway.call(
        "instances.restart",
        {**about, "reason": "x"},
        CallScope(idempotency_key="k-1", caller_address=FOREIGN_CALLER),
    )
    ticket = await gateway.call(
        "tickets.create",
        {**about, "category": "HARDWARE", "subject": "s", "details": "d"},
        CallScope(idempotency_key="k-2", caller_address=FOREIGN_CALLER),
    )
    assert isinstance(restarted, Success), restarted
    assert isinstance(ticket, Success), ticket
    return {
        "instances.get_health": {"instance_id": FOREIGN_INSTANCE},
        "instances.list_events": {"instance_id": FOREIGN_INSTANCE},
        "instances.get_operation": {"operation_id": _field(restarted, "operation_id")},
        "tickets.get": {"ticket_id": _field(ticket, "ticket_id")},
    }


def _field(result: Success, name: str) -> object:
    data = result.data
    return data[name] if isinstance(data, Mapping) else getattr(data, name)


async def test_a_record_of_another_account_is_not_found_from_a_bound_one(
    gateway: ToolGateway, seeded_ids: IdGenerator
) -> None:
    records = await _records_of_foreign(gateway)
    by_id = {
        name
        for name, spec in READS.items()
        if any(
            field.endswith("_id") and field not in spec.identity_inputs
            for field in spec.request.model_fields
        )
    }
    assert set(records) == by_id  # a new read of one record must be added above

    toolset = _bound_to_own(gateway, seeded_ids, records)
    for spec in toolset.specs():
        name = toolset.operation_name(spec.name)
        assert name is not None
        # The record exists for its owner, and for nobody else.
        owned = await gateway.call(
            name, {"account_id": FOREIGN, **records[name]}, CallScope(caller_address=FOREIGN_CALLER)
        )
        assert isinstance(owned, Success), owned
        reply = await toolset.call(spec.name, spec.request_model(**records[name]))
        assert isinstance(reply, AgentToolFailure), name
        assert reply.code == "NOT_FOUND", name


@pytest.mark.parametrize("name", ["instances.get_health", "instances.list_events"])
async def test_an_instance_id_cannot_rewrite_the_request_path(
    gateway: ToolGateway, name: str
) -> None:
    climbing = f"../../{FOREIGN}/instances/{FOREIGN_INSTANCE}"

    result = await gateway.call(name, {"account_id": OWN, "instance_id": climbing}, CallScope())

    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.INVALID_INPUT


def _bound_to_own(gateway: ToolGateway, ids: IdGenerator, names: Iterable[str]) -> GatewayToolset:
    tools = frozenset(names)
    scoped = ScopedTools(
        gateway,
        tools=tools,
        scope=CallScope(
            traversal_id=TRAVERSAL, node_id="look", visit_seq=1, caller_address=OWN_CALLER
        ),
        ids=ids,
    )
    toolset = gateway_toolset(
        scoped, sorted(tools), deadline=None, bound={name: {"account_id": OWN} for name in tools}
    )
    assert isinstance(toolset, GatewayToolset), toolset
    return toolset
