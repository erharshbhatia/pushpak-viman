"""Base of the per-area operation classes: holds the API client.

`_read_own` and `_write_own` are the only way to a customer's data: they send the caller the
engine verified and refuse the call when there is none.
"""

from collections.abc import Mapping

from pydantic import BaseModel

from connectors_gpucloud.client import SupportApi
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import OperationContext, OperationOutcome


class ApiOperations:
    def __init__(self, api: SupportApi) -> None:
        self._api = api

    async def _read_own(
        self, context: OperationContext, path: str, params: Mapping[str, str] | None = None
    ) -> OperationOutcome:
        if context.caller_address is None:
            return _nobody_served()
        return await self._api.read(path, params or {}, customer=context.caller_address)

    async def _write_own(
        self, context: OperationContext, path: str, body: Mapping[str, object]
    ) -> OperationOutcome:
        if context.caller_address is None:
            return _nobody_served()
        return await self._api.write(
            path,
            body,
            idempotency_key=context.idempotency_key,
            customer=context.caller_address,
        )


def _nobody_served() -> ToolError:
    return ToolError(
        ToolErrorCategory.AUTH, message="the call is made for no verified customer", sent=False
    )


def query(request: BaseModel, *, exclude: frozenset[str] = frozenset()) -> Mapping[str, str]:
    """The request's set fields as query parameters, without those already in the path."""
    fields = request.model_dump(mode="json", exclude_none=True, exclude=set(exclude))
    return {name: str(value) for name, value in fields.items()}
