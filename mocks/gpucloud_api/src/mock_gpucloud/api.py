"""The support API. Every route is named after the connector operation it serves, which is
what a fault rule refers to (`faults.py`).

Whatever is about an account is answered only for the customer named in `X-Customer-Contact`,
and only when the account is theirs. Looking an operation up by its idempotency key is the one
exception: the caller's own recovery does it, when no customer is there."""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query
from pydantic import BaseModel

from connectors_gpucloud.models import (
    CreateTicketRequest,
    FeedbackRequest,
    FeedbackSaved,
    GpuType,
    OperationStatus,
    QuotaIncreaseRequest,
    UsagePeriod,
)
from mock_gpucloud.deps import (
    Customer,
    IdempotencyKey,
    MockServices,
    Services,
    State,
    require_customer,
    require_own_account,
    require_token,
)
from mock_gpucloud.faults import FaultRoute
from mock_gpucloud.search import search

router = APIRouter(prefix="/v1", route_class=FaultRoute, dependencies=[Depends(require_token)])
ACCOUNT = "/accounts/{account_id}"
INSTANCE = ACCOUNT + "/instances/{instance_id}"
OWN = [Depends(require_own_account)]

type Reply = dict[str, Any]


def ok(data: BaseModel | list[Any] | dict[str, str]) -> Reply:
    if isinstance(data, BaseModel):
        return {"data": data.model_dump(mode="json")}
    if isinstance(data, list):
        return {"data": [row.model_dump(mode="json") for row in data]}
    return {"data": data}


@router.get("/health", name="health")
async def health() -> Reply:
    return ok({"status": "ok"})


# --- reads ----------------------------------------------------------------------------------


@router.get("/accounts/find", name="accounts.find")
async def find_account(identifier: str, customer: Customer, state: State) -> Reply:
    found = state.find_account(identifier)
    return ok(state.own_customer(found.account_id, customer).account)


@router.get(ACCOUNT + "/instances", name="instances.list", dependencies=OWN)
async def list_instances(account_id: str, state: State) -> Reply:
    return ok([live.view() for live in state.customer(account_id).instances.values()])


@router.get(INSTANCE + "/health", name="instances.get_health", dependencies=OWN)
async def get_health(account_id: str, instance_id: str, state: State) -> Reply:
    return ok(state.health(account_id, instance_id))


@router.get(INSTANCE + "/events", name="instances.list_events", dependencies=OWN)
async def list_events(
    account_id: str,
    instance_id: str,
    state: State,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
) -> Reply:
    return ok(state.events(account_id, instance_id, hours=hours))


@router.get(ACCOUNT + "/operations/by-key", name="instances.find_operation")
async def find_operation(account_id: str, idempotency_key: str, state: State) -> Reply:
    return ok(state.operation_by_key(account_id, idempotency_key))


@router.get(
    ACCOUNT + "/operations/{operation_id}", name="instances.get_operation", dependencies=OWN
)
async def get_operation(account_id: str, operation_id: str, state: State) -> Reply:
    return ok(state.operation(account_id, operation_id))


@router.get("/incidents", name="incidents.list_active")
async def list_incidents(state: State, region: str | None = None) -> Reply:
    return ok(state.incidents(region))


@router.get(ACCOUNT + "/usage", name="billing.get_usage_summary", dependencies=OWN)
async def get_usage(
    account_id: str, state: State, period: UsagePeriod = UsagePeriod.CURRENT_MONTH
) -> Reply:
    return ok(state.usage(account_id, period))


@router.get("/capacity", name="capacity.list")
async def list_capacity(
    state: State, gpu_type: GpuType | None = None, region: str | None = None
) -> Reply:
    return ok(
        [
            row
            for row in state.capacity
            if gpu_type in (None, row.gpu_type) and region in (None, row.region)
        ]
    )


@router.get(ACCOUNT + "/quotas", name="quotas.list", dependencies=OWN)
async def list_quotas(account_id: str, state: State) -> Reply:
    return ok(state.quotas(account_id))


@router.get("/knowledge", name="knowledge.search")
async def search_knowledge(
    query: str, state: State, limit: Annotated[int, Query(ge=1, le=10)] = 3
) -> Reply:
    return ok(search(state.articles, query, limit=limit))


@router.get(ACCOUNT + "/tickets/{ticket_id}", name="tickets.get", dependencies=OWN)
async def get_ticket(account_id: str, ticket_id: str, state: State) -> Reply:
    return ok(state.ticket(account_id, ticket_id))


# --- writes ---------------------------------------------------------------------------------


@router.post(INSTANCE + "/restart", name="instances.restart", status_code=202, dependencies=OWN)
async def restart_instance(
    account_id: str,
    instance_id: str,
    reason: Annotated[str, Body(embed=True, min_length=1, max_length=500)],
    key: IdempotencyKey,
    services: Services,
) -> Reply:
    known = set(services.state.records.operations)
    operation = services.state.restart(account_id, instance_id, key=key)
    if operation.operation_id not in known:
        _finish_later(services, operation.operation_id)
    return ok(operation)


@router.post(ACCOUNT + "/tickets", name="tickets.create", status_code=201, dependencies=OWN)
async def create_ticket(
    account_id: str, body: dict[str, Any], key: IdempotencyKey, state: State
) -> Reply:
    request = CreateTicketRequest.model_validate({**body, "account_id": account_id})
    return ok(state.open_ticket(account_id, request, key=key))


@router.post(
    ACCOUNT + "/quota-requests", name="quotas.request_increase", status_code=201, dependencies=OWN
)
async def request_quota_increase(
    account_id: str, body: dict[str, Any], key: IdempotencyKey, state: State
) -> Reply:
    request = QuotaIncreaseRequest.model_validate({**body, "account_id": account_id})
    return ok(state.request_quota(account_id, request, key=key))


@router.post("/feedback", name="feedback.submit", status_code=201)
async def submit_feedback(
    body: FeedbackRequest,
    key: IdempotencyKey,
    state: State,
    x_customer_contact: Annotated[str, Header()] = "",
) -> Reply:
    if body.account_id is not None:
        require_own_account(body.account_id, require_customer(x_customer_contact), state)
    return ok(FeedbackSaved(feedback_id=state.save_feedback(body, key=key)))


def _finish_later(services: MockServices, operation_id: str) -> None:
    """A live demo's restart ends by itself, with its callback; a test ends it explicitly."""
    delay_s = services.settings.restart_finishes_after_s
    if delay_s is None:
        return

    async def finish() -> None:
        operation = services.state.records.operations.get(operation_id)
        if operation is None or operation.status is not OperationStatus.IN_PROGRESS:
            return
        await services.sender.send(
            services.state.finish_operation(operation_id, OperationStatus.SUCCEEDED)
        )

    services.sender.later(delay_s, finish)
