"""The per-app services, and what every API route needs from a request."""

import hmac
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Header, Request

from connectors_gpucloud.models import ApiErrorCode
from mock_gpucloud.config import MockSettings
from mock_gpucloud.errors import ApiError
from mock_gpucloud.faults import FaultInjector
from mock_gpucloud.state import MockState
from mock_gpucloud.webhooks import CallbackSender


@dataclass(frozen=True, slots=True)
class MockServices:
    settings: MockSettings
    state: MockState
    sender: CallbackSender
    faults: FaultInjector


def get_services(request: Request) -> MockServices:
    services = request.app.state.services
    if not isinstance(services, MockServices):
        raise TypeError("app.state.services is not set; build the app with create_app()")
    return services


def get_state(request: Request) -> MockState:
    return get_services(request).state


Services = Annotated[MockServices, Depends(get_services)]
State = Annotated[MockState, Depends(get_state)]


def require_token(services: Services, authorization: Annotated[str, Header()] = "") -> None:
    expected = f"Bearer {services.settings.api_token.get_secret_value()}"
    if not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise ApiError(ApiErrorCode.UNAUTHORIZED, "The API token is missing or wrong")


def require_key(idempotency_key: Annotated[str, Header()] = "") -> str:
    if not idempotency_key.strip():
        raise ApiError(ApiErrorCode.INVALID_INPUT, "Idempotency-Key is required")
    return idempotency_key


def require_customer(x_customer_contact: Annotated[str, Header()] = "") -> str:
    """The customer the caller acts for, as its channel verified them."""
    contact = unquote(x_customer_contact).strip()
    if not contact:
        raise ApiError(ApiErrorCode.UNAUTHORIZED, "X-Customer-Contact is required")
    return contact


Customer = Annotated[str, Depends(require_customer)]


def require_own_account(account_id: str, customer: Customer, state: State) -> None:
    """Another customer's account is as unknown as one that does not exist."""
    state.own_customer(account_id, customer)


IdempotencyKey = Annotated[str, Depends(require_key)]
