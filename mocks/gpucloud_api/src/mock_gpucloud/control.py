"""Control API for tests, the simulator and local demos. It has no authentication, only
the refusal of other sites' pages (`local_only.py`): never expose the mock beyond the local
machine.

- `GET|POST /_control/scenario`: list the fixtures; load bundled ids (`{"ids": ["healthy"]}`)
  or inline ones (`{"fixtures": [{"base": "healthy", "data": {...}}]}`). Loading resets
  everything created, the faults and the clock offset.
- `GET /_control/customers`: the loaded customers. `GET /_control/state`: what was created.
- `GET|POST|DELETE /_control/faults`: see, set or clear fault rules.
- `GET|POST /_control/clock`: read the clock, or move it forward by `seconds`.
- `GET|POST /_control/operation/{id}`: see an operation; end it and send the signed callback.
"""

from datetime import datetime, timedelta
from typing import Literal, Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from connectors_gpucloud.models import (
    FeedbackRequest,
    InstanceOperation,
    OperationStatus,
    QuotaIncrease,
    Ticket,
)
from mock_gpucloud.deps import MockServices, Services, State
from mock_gpucloud.faults import FaultRule
from mock_gpucloud.fixtures import (
    Covers,
    UnknownFixture,
    build_inline,
    bundled_ids,
    load_bundled,
)
from mock_gpucloud.state import FixtureConflict
from mock_gpucloud.webhooks import Delivery

router = APIRouter(prefix="/_control", tags=["control"])


class ControlModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InlineFixture(ControlModel):
    base: str | None = None
    data: dict[str, JsonValue]


class ScenarioLoad(ControlModel):
    ids: list[str] | None = Field(default=None, min_length=1)
    fixtures: list[InlineFixture] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.ids is None) == (self.fixtures is None):
            raise ValueError("give either ids or fixtures")
        return self


class FixtureInfo(ControlModel):
    id: str
    summary: str
    description: str
    covers: Covers


class ScenarioInfo(ControlModel):
    loaded: list[str]
    fixtures: list[FixtureInfo]


class CustomerInfo(ControlModel):
    fixture: str
    account_id: str
    company: str
    phone: str
    summary: str


class StateSnapshot(ControlModel):
    now: datetime
    operations: list[InstanceOperation]
    tickets: list[Ticket]
    quota_requests: list[QuotaIncrease]
    feedback: list[FeedbackRequest]
    deliveries: list[Delivery]


class FaultsUpdate(ControlModel):
    faults: list[FaultRule]
    mode: Literal["replace", "append"] = "replace"


class ClockAdvance(ControlModel):
    seconds: float = Field(ge=0)


class ClockInfo(ControlModel):
    now: datetime


class OperationOutcome(ControlModel):
    status: Literal[OperationStatus.SUCCEEDED, OperationStatus.FAILED]
    detail: str | None = None
    send_callback: bool = True
    copies: int = Field(default=1, ge=1, le=5, description="Duplicate deliveries, for tests")


@router.get("/scenario")
async def get_scenario(state: State) -> ScenarioInfo:
    return ScenarioInfo(
        loaded=[fixture.id for fixture in state.fixtures],
        fixtures=[
            FixtureInfo(
                id=fixture.id,
                summary=fixture.summary,
                description=fixture.description,
                covers=fixture.covers,
            )
            for fixture in load_bundled(bundled_ids())
        ],
    )


@router.post("/scenario")
async def load_scenario(body: ScenarioLoad, services: Services) -> ScenarioInfo:
    try:
        fixtures = (
            load_bundled(body.ids)
            if body.ids is not None
            else [build_inline(item.base, item.data) for item in body.fixtures or []]
        )
        services.sender.cancel_pending()
        services.state.clock.reset()
        services.state.load(fixtures)
    except UnknownFixture as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ValidationError, FixtureConflict) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    services.faults.replace([rule for fixture in fixtures for rule in fixture.faults])
    return await get_scenario(services.state)


@router.get("/customers")
async def get_customers(state: State) -> list[CustomerInfo]:
    return [
        CustomerInfo(
            fixture=live.fixture_id,
            account_id=live.account.account_id,
            company=live.account.company,
            phone=live.account.phone,
            summary=live.fixture_summary,
        )
        for live in state.customers()
    ]


@router.get("/state")
async def get_state_snapshot(services: Services) -> StateSnapshot:
    records = services.state.records
    return StateSnapshot(
        now=services.state.clock.now(),
        operations=list(records.operations.values()),
        tickets=list(records.tickets.values()),
        quota_requests=list(records.quota_requests.values()),
        feedback=records.feedback,
        deliveries=services.sender.deliveries,
    )


@router.get("/faults")
async def get_faults(services: Services) -> list[FaultRule]:
    return services.faults.rules


@router.post("/faults")
async def set_faults(body: FaultsUpdate, services: Services) -> list[FaultRule]:
    (services.faults.replace if body.mode == "replace" else services.faults.add)(body.faults)
    return services.faults.rules


@router.delete("/faults")
async def clear_faults(services: Services) -> list[FaultRule]:
    services.faults.replace([])
    return []


@router.get("/clock")
async def get_clock(state: State) -> ClockInfo:
    return ClockInfo(now=state.clock.now())


@router.post("/clock")
async def advance_clock(body: ClockAdvance, state: State) -> ClockInfo:
    return ClockInfo(now=state.clock.advance(timedelta(seconds=body.seconds)))


@router.get("/operation/{operation_id}")
async def get_operation(operation_id: str, services: Services) -> InstanceOperation:
    return _operation(services, operation_id)


@router.post("/operation/{operation_id}")
async def end_operation(
    operation_id: str, body: OperationOutcome, services: Services
) -> list[Delivery]:
    """End the operation and send its callback. Repeating the same status sends the same
    event again; another status is refused (409)."""
    operation = _operation(services, operation_id)
    if operation.status not in (OperationStatus.IN_PROGRESS, body.status):
        raise HTTPException(status_code=409, detail=f"it already ended as {operation.status}")
    event = services.state.finish_operation(operation_id, body.status, detail=body.detail)
    if not body.send_callback:
        return []
    return [await services.sender.send(event) for _ in range(body.copies)]


def _operation(services: MockServices, operation_id: str) -> InstanceOperation:
    found = services.state.records.operations.get(operation_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no operation {operation_id}")
    return found
