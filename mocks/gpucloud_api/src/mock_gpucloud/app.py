"""The mock's FastAPI app: `uvicorn mock_gpucloud.app:create_app --factory --port 8081`.

Tests and the simulator build it in-process (`create_app(settings, clock=..., http_client=...)`)
and call it through `httpx.ASGITransport`. All state is made here, so it works without the
lifespan, which only closes the callback client.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from starlette.responses import JSONResponse

from connectors_gpucloud.models import ApiErrorCode
from engine.domain.clock import Clock, SystemClock
from mock_gpucloud import api, control
from mock_gpucloud.clock import MockClock
from mock_gpucloud.config import MockSettings
from mock_gpucloud.deps import MockServices
from mock_gpucloud.errors import ApiError
from mock_gpucloud.faults import FaultInjector
from mock_gpucloud.fixtures import load_articles, load_bundled, load_capacity
from mock_gpucloud.local_only import LocalOnlyMiddleware
from mock_gpucloud.state import MockState
from mock_gpucloud.webhooks import CallbackSender


def create_app(
    settings: MockSettings | None = None,
    *,
    clock: Clock | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    settings = settings or MockSettings()
    state = MockState(
        clock=MockClock(clock or SystemClock()),
        capacity=load_capacity(),
        articles=load_articles(),
    )
    faults = FaultInjector(hang_s=settings.timeout_hang_s)
    if settings.scenarios:
        fixtures = load_bundled(settings.scenarios)
        state.load(fixtures)
        faults.replace([rule for fixture in fixtures for rule in fixture.faults])
    sender = CallbackSender(
        engine_url=settings.engine_url,
        secret=settings.callback_secret.get_secret_value(),
        timeout_s=settings.callback_timeout_s,
        client=http_client,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await sender.aclose()

    app = FastAPI(title="Mock Akasha Compute support API", lifespan=lifespan)
    app.state.services = MockServices(settings=settings, state=state, sender=sender, faults=faults)
    app.state.faults = faults
    app.add_middleware(LocalOnlyMiddleware, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type"],
        )
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(ValidationError, _invalid)
    app.include_router(api.router)
    app.include_router(control.router)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    return app


async def _api_error(_: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, ApiError):
        raise error
    return error.response()


async def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    if request.url.path.startswith("/v1/"):
        return await _invalid(request, error)
    if not isinstance(error, RequestValidationError):
        raise error
    # The control API keeps FastAPI's details: its callers are developers.
    return await request_validation_exception_handler(request, error)


async def _invalid(_: Request, error: Exception) -> JSONResponse:
    """A bad request in the API's own error body; it names the fields, never their values."""
    if not isinstance(error, RequestValidationError | ValidationError):
        raise error
    fields = sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})
    return ApiError(ApiErrorCode.INVALID_INPUT, f"Invalid: {', '.join(fields)}").response()
