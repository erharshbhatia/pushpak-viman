"""Every operation against the in-process mock API: the contracts agree on both sides."""

from decimal import Decimal

import httpx
import pytest
from pydantic import BaseModel, TypeAdapter

from connectors_gpucloud.connector import GpuCloudConnector
from connectors_gpucloud.models import (
    Account,
    CreateTicketRequest,
    FeedbackRequest,
    GpuCapacity,
    Incident,
    Instance,
    InstanceEvent,
    InstanceHealth,
    InstanceOperation,
    KnowledgeArticle,
    Quota,
    QuotaIncrease,
    QuotaIncreaseRequest,
    RestartInstanceRequest,
    TicketCategory,
    UsageSummary,
)
from engine.graph.tools import OpClass
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import OperationContext, OperationSpec, RawResponse
from tests.connectors_gpucloud.conftest import HandlerConnector, World

SPECS = {spec.name: spec for spec in GpuCloudConnector.operation_specs()}
RESTART = RestartInstanceRequest(account_id="AK-1001", instance_id="gpu-nil-01", reason="It hangs")


CALLERS = {"AK-1001": "5550100001", "AK-1003": "5550100003", "AK-1006": "5550100006"}


def keyed(
    key: str | None = "key-1", *, caller: str | None = CALLERS["AK-1001"]
) -> OperationContext:
    return OperationContext(idempotency_key=key, caller_address=caller)


async def call(connector: GpuCloudConnector, name: str, request: dict[str, object]) -> object:
    bound = next(item for item in connector.operations() if item.spec.name == name)
    # The account's own customer asks (AK-1001's when the request names no account).
    caller = CALLERS[str(request.get("account_id", "AK-1001"))]
    context = OperationContext(caller_address=caller)
    reply = await bound.handler(bound.spec.request.model_validate(request), context)
    assert isinstance(reply, RawResponse), reply
    return TypeAdapter(bound.spec.response).validate_python(reply.data)


@pytest.mark.parametrize("spec", SPECS.values(), ids=SPECS)
def test_every_operation_explains_itself(spec: OperationSpec) -> None:
    assert spec.title
    assert spec.group
    assert spec.description
    assert len(spec.description) > 40
    assert spec.business_errors == set(spec.business_error_labels)


def test_every_request_field_of_a_read_is_described() -> None:
    for spec in SPECS.values():
        if spec.op_class is OpClass.READ:
            for name, field in spec.request.model_fields.items():
                assert field.description, f"{spec.name}.{name}"


def test_contact_details_are_marked_personal() -> None:
    def personal(model: type[BaseModel]) -> set[str]:
        return {
            name
            for name, field in model.model_fields.items()
            if isinstance(field.json_schema_extra, dict) and field.json_schema_extra.get("pii")
        }

    assert personal(Account) == {"contact_name", "email", "phone"}
    assert personal(FeedbackRequest) == {"comment"}
    assert personal(CreateTicketRequest) == {"details"}


@pytest.mark.parametrize("identifier", ["AK-1001", "Asha.Verma@example.com", "+91 55501 00001"])
async def test_an_account_is_found_by_id_email_or_phone(world: World, identifier: str) -> None:
    account = await call(world.connector, "accounts.find", {"identifier": identifier})
    assert isinstance(account, Account)
    assert account.account_id == "AK-1001"


async def test_reads_return_typed_data(world: World) -> None:
    account = {"account_id": "AK-1003"}
    instance = {**account, "instance_id": "gpu-meg-01"}
    connector = world.connector

    instances = await call(connector, "instances.list", dict(account))
    assert isinstance(instances, list)
    assert isinstance(instances[0], Instance)

    health = await call(connector, "instances.get_health", dict(instance))
    assert isinstance(health, InstanceHealth)
    assert [xid.code for xid in health.xid_errors] == [79]
    assert health.ecc_uncorrected_total == 6

    events = await call(connector, "instances.list_events", {**instance, "hours": 1})
    assert isinstance(events, list)
    assert isinstance(events[0], InstanceEvent)
    assert [event.kind for event in events] == ["DRIVER_ERROR", "ECC_UNCORRECTED"]

    usage = await call(connector, "billing.get_usage_summary", {**account, "period": "LAST_MONTH"})
    assert isinstance(usage, UsageSummary)
    assert usage.total_cost == Decimal("275000.00")
    assert usage.period_start.isoformat() == "2026-08-01"

    quotas = await call(connector, "quotas.list", dict(account))
    assert isinstance(quotas, list)
    assert isinstance(quotas[0], Quota)

    ticket = await call(
        connector, "tickets.get", {"account_id": "AK-1006", "ticket_id": "TCK-900001"}
    )
    assert ticket


async def test_shared_reads_filter(world: World) -> None:
    incidents = await call(world.connector, "incidents.list_active", {"region": "chennai-1"})
    assert isinstance(incidents, list)
    assert isinstance(incidents[0], Incident)
    assert await call(world.connector, "incidents.list_active", {"region": "mumbai-1"}) == []

    capacity = await call(world.connector, "capacity.list", {"gpu_type": "H100"})
    assert isinstance(capacity, list)
    assert isinstance(capacity[0], GpuCapacity)
    assert {row.gpu_type for row in capacity} == {"H100"}

    articles = await call(world.connector, "knowledge.search", {"query": "Xid 79", "limit": 1})
    assert isinstance(articles, list)
    assert isinstance(articles[0], KnowledgeArticle)
    assert articles[0].article_id == "KB-102"
    assert await call(world.connector, "knowledge.search", {"query": "zzzz"}) == []


async def test_another_accounts_instance_is_not_found(world: World) -> None:
    request = SPECS["instances.get_health"].request.model_validate(
        {"account_id": "AK-1001", "instance_id": "gpu-meg-01"}
    )
    reply = await world.connector.get_health(request, keyed())
    assert isinstance(reply, ToolError)
    assert (reply.category, reply.business_reason) == (ToolErrorCategory.NOT_FOUND, "NOT_FOUND")


async def test_a_repeated_key_gives_the_first_result(world: World) -> None:
    ticket = CreateTicketRequest(
        account_id="AK-1001",
        instance_id="gpu-nil-01",
        category=TicketCategory.HARDWARE,
        subject="GPU fault",
        details="Xid 79 was seen",
    )
    first = await world.connector.create_ticket(ticket, keyed())
    again = await world.connector.create_ticket(ticket, keyed())
    other = await world.connector.create_ticket(ticket, keyed("key-2"))
    assert isinstance(first, RawResponse)
    assert isinstance(other, RawResponse)
    assert isinstance(again, RawResponse)
    assert again.data == first.data != other.data

    feedback = FeedbackRequest(topic="Restart", rating=5)
    assert isinstance(await world.connector.submit_feedback(feedback, keyed()), RawResponse)


async def test_quota_rules(world: World) -> None:
    def ask(limit: int) -> QuotaIncreaseRequest:
        return QuotaIncreaseRequest(
            account_id="AK-1005", quota_id="a100-hyderabad-1", requested_limit=limit, reason="More"
        )

    low = await world.connector.request_quota_increase(ask(8), keyed("a", caller="5550100005"))
    accepted = await world.connector.request_quota_increase(
        ask(16), keyed("b", caller="5550100005")
    )
    second = await world.connector.request_quota_increase(ask(24), keyed("c", caller="5550100005"))
    assert isinstance(low, ToolError)
    assert low.business_reason == "LIMIT_NOT_HIGHER"
    assert isinstance(accepted, RawResponse)
    assert QuotaIncrease.model_validate(accepted.data).status == "UNDER_REVIEW"
    assert isinstance(second, ToolError)
    assert second.business_reason == "REQUEST_ALREADY_OPEN"


async def test_a_second_restart_is_refused_while_one_runs(world: World) -> None:
    first = await world.connector.restart_instance(RESTART, keyed())
    second = await world.connector.restart_instance(RESTART, keyed("key-2"))
    assert isinstance(first, RawResponse)
    assert InstanceOperation.model_validate(first.data).status == "IN_PROGRESS"
    assert isinstance(second, ToolError)
    assert second.business_reason == "OPERATION_IN_PROGRESS"


async def test_a_lost_restart_reply_is_reconciled_as_done(world: World) -> None:
    await world.fault("instances.restart", "lost_reply")
    lost = await world.connector.restart_instance(RESTART, keyed())
    assert isinstance(lost, ToolError)
    assert lost.category is ToolErrorCategory.UNKNOWN_OUTCOME
    found = await world.connector.reconcile_restart(RESTART, keyed())
    assert isinstance(found, RawResponse)
    assert InstanceOperation.model_validate(found.data).operation_id == "op-000001"


async def test_a_restart_that_never_arrived_is_reconciled_as_not_done(world: World) -> None:
    await world.fault("instances.restart", "error")
    failed = await world.connector.restart_instance(RESTART, keyed())
    assert isinstance(failed, ToolError)
    assert failed.category is ToolErrorCategory.UNKNOWN_OUTCOME
    missing = await world.connector.reconcile_restart(RESTART, keyed())
    assert isinstance(missing, ToolError)
    assert missing.category is ToolErrorCategory.NOT_FOUND


async def test_a_reconcile_that_cannot_look_stays_unknown(world: World) -> None:
    await world.fault("instances.find_operation", "error")
    reply = await world.connector.reconcile_restart(RESTART, keyed())
    assert isinstance(reply, ToolError)
    assert reply.category is ToolErrorCategory.TRANSIENT


async def test_a_write_without_a_key_is_never_sent(connector_on: HandlerConnector) -> None:
    async def refuse(_: httpx.Request) -> httpx.Response:
        raise AssertionError("the request was sent")

    reply = await connector_on(refuse).restart_instance(RESTART, keyed(None))
    assert isinstance(reply, ToolError)
    assert reply.sent is False


async def test_a_bare_404_is_a_fault_not_an_answer(connector_on: HandlerConnector) -> None:
    async def proxy_page(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="<html>not here</html>")

    reply = await connector_on(proxy_page).reconcile_restart(RESTART, keyed())
    assert isinstance(reply, ToolError)
    assert reply.category is ToolErrorCategory.SCHEMA_MISMATCH


async def test_a_connection_that_never_opened_was_not_sent(connector_on: HandlerConnector) -> None:
    async def refused(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    reply = await connector_on(refused).restart_instance(RESTART, keyed())
    assert isinstance(reply, ToolError)
    assert (reply.category, reply.sent) == (ToolErrorCategory.TRANSIENT, False)


OF_AN_ACCOUNT: dict[str, dict[str, object]] = {
    "accounts.find": {"identifier": "AK-1006"},
    "billing.get_usage_summary": {},
    "feedback.submit": {"topic": "Restart", "rating": 5},
    "instances.get_health": {"instance_id": "gpu-ara-02"},
    "instances.get_operation": {"operation_id": "op-000001"},
    "instances.list": {},
    "instances.list_events": {"instance_id": "gpu-ara-02"},
    "instances.restart": {"instance_id": "gpu-ara-02", "reason": "It hangs"},
    "quotas.list": {},
    "quotas.request_increase": {
        "quota_id": "a100-mumbai-1",
        "requested_limit": 64,
        "reason": "More",
    },
    "tickets.create": {"category": "HARDWARE", "subject": "Fault", "details": "It hangs"},
    "tickets.get": {"ticket_id": "TCK-900001"},
}
"""Every operation that can touch an account, asked about AK-1006."""


def test_every_operation_about_an_account_is_covered() -> None:
    public = {"capacity.list", "incidents.list_active", "knowledge.search"}
    assert set(SPECS) == set(OF_AN_ACCOUNT) | public


async def _about_ak_1006(world: World, name: str, caller: str | None) -> object:
    bound = next(item for item in world.connector.operations() if item.spec.name == name)
    fields = {**OF_AN_ACCOUNT[name]}
    if "account_id" in bound.spec.request.model_fields:
        fields["account_id"] = "AK-1006"
    return await bound.handler(
        bound.spec.request.model_validate(fields), keyed("attack", caller=caller)
    )


@pytest.mark.parametrize("name", OF_AN_ACCOUNT)
@pytest.mark.parametrize("caller", ["5550100001", "5550100099", "someone@example.com", "web-user"])
async def test_another_customers_account_is_not_found(world: World, name: str, caller: str) -> None:
    reply = await _about_ak_1006(world, name, caller)

    assert isinstance(reply, ToolError), reply
    assert reply.status_code == 404
    assert reply.message == "No account matches"


@pytest.mark.parametrize("name", sorted(set(OF_AN_ACCOUNT) - {"feedback.submit"}))
async def test_an_account_is_never_asked_about_for_nobody(world: World, name: str) -> None:
    reply = await _about_ak_1006(world, name, None)

    assert isinstance(reply, ToolError), reply
    assert (reply.category, reply.sent) == (ToolErrorCategory.AUTH, False)


async def test_a_country_code_does_not_hide_the_owner(world: World) -> None:
    reply = await _about_ak_1006(world, "instances.list", "+91 55501 00006")

    assert isinstance(reply, RawResponse), reply


async def test_feedback_about_an_account_needs_its_customer(world: World) -> None:
    refused = await _about_ak_1006(world, "feedback.submit", None)
    assert isinstance(refused, ToolError)
    assert refused.category is ToolErrorCategory.AUTH
