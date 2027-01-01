"""HTTP client of the Akasha Compute API, and how its replies become gateway outcomes.

A success is `{"data": ...}`; everything else is `{"error": {"code", "message"}}`. A code the
customer's workflow can act on (`BUSINESS_CODES`) becomes a business error; the rest are
faults. A write whose reply was lost or was a server error may have taken effect, so it ends
as `UNKNOWN_OUTCOME` and the engine reconciles it instead of sending it again blindly.

Every call about an account names the customer it is made for (`CUSTOMER_HEADER`), as the
channel verified them. The API answers only for that customer's own accounts; an account ID in
the request selects one of them and proves nothing.
"""

from collections.abc import Mapping
from typing import Final, Protocol
from urllib.parse import quote

import httpx
from pydantic import SecretStr, ValidationError

from connectors_gpucloud.models import ApiErrorBody, ApiErrorCode
from engine.tools.errors import ToolError, ToolErrorCategory, http_status_category
from engine.tools.sdk import OperationOutcome, RawResponse

IDEMPOTENCY_HEADER: Final = "Idempotency-Key"
CUSTOMER_HEADER: Final = "X-Customer-Contact"
"""The verified channel address of the customer being served, percent-encoded."""

BUSINESS_CODES: Final[Mapping[ApiErrorCode, ToolErrorCategory]] = {
    ApiErrorCode.NOT_FOUND: ToolErrorCategory.NOT_FOUND,
    ApiErrorCode.OPERATION_IN_PROGRESS: ToolErrorCategory.CONFLICT,
    ApiErrorCode.INSTANCE_STOPPED: ToolErrorCategory.BUSINESS_REJECTION,
    ApiErrorCode.REQUEST_ALREADY_OPEN: ToolErrorCategory.CONFLICT,
    ApiErrorCode.LIMIT_NOT_HIGHER: ToolErrorCategory.BUSINESS_REJECTION,
}


class SupportApi(Protocol):
    """What the operations need from the provider."""

    async def read(
        self, path: str, params: Mapping[str, str], *, customer: str | None = None
    ) -> OperationOutcome: ...

    async def write(
        self,
        path: str,
        body: Mapping[str, object],
        *,
        idempotency_key: str | None,
        customer: str | None = None,
    ) -> OperationOutcome: ...


class HttpSupportApi:
    """`SupportApi` over httpx with a bearer token."""

    def __init__(self, client: httpx.AsyncClient, *, api_token: SecretStr) -> None:
        self._client = client
        self._token = api_token

    async def read(
        self, path: str, params: Mapping[str, str], *, customer: str | None = None
    ) -> OperationOutcome:
        return await self._send("GET", path, params=params, headers=_customer(customer))

    async def write(
        self,
        path: str,
        body: Mapping[str, object],
        *,
        idempotency_key: str | None,
        customer: str | None = None,
    ) -> OperationOutcome:
        if idempotency_key is None:
            return ToolError(
                ToolErrorCategory.INVALID_INPUT,
                message="a write needs an idempotency key",
                sent=False,
            )
        return await self._send(
            "POST",
            path,
            body=body,
            headers={IDEMPOTENCY_HEADER: idempotency_key, **_customer(customer)},
        )

    async def ping(self) -> ToolError | None:
        """Whether the API answers at all."""
        outcome = await self._send("GET", "/v1/health")
        return outcome if isinstance(outcome, ToolError) else None

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> OperationOutcome:
        sent_headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            **(headers or {}),
        }
        try:
            response = await self._client.request(
                method, path, params=params, json=body, headers=sent_headers
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            return ToolError(ToolErrorCategory.TRANSIENT, message=repr(error), sent=False)
        except httpx.TransportError as error:
            return ToolError(ToolErrorCategory.TRANSIENT, message=repr(error), sent=None)
        return map_response(response, is_write=method == "POST")


def _customer(address: str | None) -> dict[str, str]:
    return {} if address is None else {CUSTOMER_HEADER: quote(address, safe="+@")}


def map_response(response: httpx.Response, *, is_write: bool) -> OperationOutcome:
    body = _json(response)
    if response.is_success:
        if isinstance(body, dict) and "data" in body:
            return RawResponse(data=body["data"], evidence=body, status_code=response.status_code)
        category = (
            ToolErrorCategory.UNKNOWN_OUTCOME if is_write else ToolErrorCategory.SCHEMA_MISMATCH
        )
        return ToolError(
            category,
            message="the reply has no data",
            evidence=body,
            status_code=response.status_code,
        )
    return _failure(response, body, is_write=is_write)


def _failure(response: httpx.Response, body: object, *, is_write: bool) -> ToolError:
    status = response.status_code
    try:
        detail = ApiErrorBody.model_validate(body).error
    except ValidationError:
        detail = None
    business = BUSINESS_CODES.get(detail.code) if detail is not None and status < 500 else None
    if business is not None and detail is not None:
        return ToolError(
            business,
            business_reason=detail.code.value,
            message=detail.message,
            evidence=body,
            status_code=status,
        )
    category = http_status_category(status) or ToolErrorCategory.SCHEMA_MISMATCH
    if category.is_business:
        # A bare 404 or 409 is not an answer about the customer's data (a wrong URL, a proxy).
        category = ToolErrorCategory.SCHEMA_MISMATCH
    if is_write and status >= 500:
        category = ToolErrorCategory.UNKNOWN_OUTCOME
    return ToolError(
        category,
        message=detail.message if detail is not None else f"HTTP {status}",
        retry_after_s=_retry_after(response),
        evidence=body,
        status_code=status,
        sent=True,
    )


def _json(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return None


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None
