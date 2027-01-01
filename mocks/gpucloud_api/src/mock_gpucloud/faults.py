"""Fault injection, by operation name (`instances.get_health`; `*` is every operation).

- `error`: HTTP 503 before anything happens.
- `lost_reply`: the operation runs, then its reply is replaced by HTTP 504. A write took
  effect although its caller cannot know, which is what reconciliation is for.
- `timeout`: the operation runs, then its reply is held for `MOCK_GPUCLOUD_TIMEOUT_HANG_S`.

Every API route is named after the connector operation it serves, so `FaultRoute` needs no
table of paths.
"""

import asyncio
from collections.abc import Callable, Coroutine
from enum import StrEnum
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from connectors_gpucloud.models import ApiErrorCode
from mock_gpucloud.errors import ApiError

EVERY_OPERATION = "*"


class FaultKind(StrEnum):
    ERROR = "error"
    LOST_REPLY = "lost_reply"
    TIMEOUT = "timeout"


class FaultRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation: str
    kind: FaultKind
    times: int = Field(default=1, ge=1)


class FaultInjector:
    """The active rules; each is used up after `times` calls."""

    def __init__(self, *, hang_s: float) -> None:
        self.hang_s = hang_s
        self._rules: list[FaultRule] = []

    @property
    def rules(self) -> list[FaultRule]:
        return list(self._rules)

    def replace(self, rules: list[FaultRule]) -> None:
        self._rules = list(rules)

    def add(self, rules: list[FaultRule]) -> None:
        self._rules.extend(rules)

    def take(self, operation: str) -> FaultKind | None:
        for index, rule in enumerate(self._rules):
            if rule.operation not in (operation, EVERY_OPERATION):
                continue
            if rule.times == 1:
                del self._rules[index]
            else:
                self._rules[index] = rule.model_copy(update={"times": rule.times - 1})
            return rule.kind
        return None


class FaultRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def with_faults(request: Request) -> Response:
            injector = request.app.state.faults
            if not isinstance(injector, FaultInjector):
                raise TypeError("app.state.faults is not set; build the app with create_app()")
            kind = injector.take(self.name)
            if kind is FaultKind.ERROR:
                raise ApiError(ApiErrorCode.UNAVAILABLE, "Injected fault: service unavailable")
            response = await handle(request)
            if kind is FaultKind.LOST_REPLY:
                raise ApiError(ApiErrorCode.GATEWAY_TIMEOUT, "Injected fault: the reply was lost")
            if kind is FaultKind.TIMEOUT:
                await asyncio.sleep(injector.hang_s)
            return response

        return with_faults
