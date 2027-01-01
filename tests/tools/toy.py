"""A generic toy connector for gateway tests: scripted outcomes per operation."""

import asyncio
from collections import deque
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from engine.graph.tools import OpClass
from engine.tools.errors import ToolError
from engine.tools.sdk import (
    Connector,
    Freshness,
    OperationContext,
    OperationOutcome,
    RawResponse,
    RetryPolicy,
    assumed_contract,
    operation,
)


class ItemRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str


class Item(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str
    price: Decimal
    note: str | None = None


class CreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str
    quantity: int


@dataclass(frozen=True)
class Slow:
    """An attempt that sleeps `seconds` before returning `then` (to trip timeouts)."""

    seconds: float
    then: OperationOutcome


class SimulatedCrash(BaseException):
    """The process died: nothing after this point runs (BaseException, like a kill)."""


@dataclass(frozen=True)
class CrashAfter:
    """The provider applies the call, then our process dies before recording its outcome."""


type Step = OperationOutcome | Slow | CrashAfter


class ToyConnector(Connector):
    package = "acme"

    def __init__(self) -> None:
        self.script: dict[str, deque[Step]] = {}
        self.calls: list[tuple[str, BaseModel, OperationContext]] = []

    def will(self, name: str, *outcomes: Step) -> None:
        """Queue outcomes for `name`, one per attempt."""
        self.script.setdefault(name, deque()).extend(outcomes)

    async def _next(
        self, name: str, request: BaseModel, context: OperationContext
    ) -> OperationOutcome:
        self.calls.append((name, request, context))
        outcome = self.script[name].popleft()
        if isinstance(outcome, CrashAfter):
            raise SimulatedCrash(f"crashed after {name}")
        if isinstance(outcome, Slow):
            await asyncio.sleep(outcome.seconds)
            return outcome.then
        return outcome

    def count(self, name: str) -> int:
        return sum(1 for called, _, _ in self.calls if called == name)

    @operation(
        "items.get",
        op_class=OpClass.READ,
        request=ItemRequest,
        response=Item,
        freshness=Freshness.NEAR,
        timeout_s=0.2,
        retry=RetryPolicy(max_attempts=3, base_delay_s=0.1, max_delay_s=1.0),
        business_errors=("NOT_FOUND", "DISCONTINUED"),
    )
    async def get_item(self, request: ItemRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.get", request, context)

    @operation(
        "items.list",
        op_class=OpClass.READ,
        request=ItemRequest,
        response=list[Item],
        readiness=assumed_contract(),
    )
    async def list_items(self, request: ItemRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.list", request, context)

    @operation(
        "items.describe",
        op_class=OpClass.READ,
        request=ItemRequest,
        response=Item,
        absent_is_unknown=True,
    )
    async def describe(self, request: ItemRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.describe", request, context)

    @operation(
        "items.create",
        op_class=OpClass.WRITE_RECONCILABLE,
        request=CreateRequest,
        response=Item,
        timeout_s=0.2,
        reconcile="find_created",
    )
    async def create(self, request: CreateRequest, context: OperationContext) -> OperationOutcome:
        return await self._next("items.create", request, context)

    async def find_created(
        self, request: CreateRequest, context: OperationContext
    ) -> OperationOutcome:
        return await self._next("items.find_created", request, context)


def item(item_id: str = "i-1", price: str = "12.50") -> RawResponse:
    return RawResponse(
        data={"item_id": item_id, "price": price}, evidence={"raw": True}, status_code=200
    )


__all__ = [
    "CrashAfter",
    "CreateRequest",
    "Item",
    "ItemRequest",
    "SimulatedCrash",
    "Slow",
    "ToolError",
    "ToyConnector",
    "item",
]
