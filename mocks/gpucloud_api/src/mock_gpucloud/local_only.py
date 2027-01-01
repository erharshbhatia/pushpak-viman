"""Keeps web pages of other sites away from the mock, which has no sign-in.

A page in the developer's browser can reach 127.0.0.1. The `Host` rule stops one that points
its own domain at this machine (DNS rebinding); the origin rule stops the rest, for reads too,
because the control API lists customers. The engine's own local-only policy decides both.
"""

from http import HTTPStatus

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from engine.entrypoints.api.local_only import (
    LOCAL_HOST_HEADERS,
    LocalOnlyPolicy,
    host_header_name,
)
from mock_gpucloud.config import MockSettings


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, *, settings: MockSettings) -> None:
        self._app = app
        self._policy = LocalOnlyPolicy.of(
            api="mock",
            needs_client_header=False,
            guards_reads=True,
            allowed_hosts=settings.allowed_hosts,
            allowed_origins=settings.cors_origins,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        reason = self._refusal(Request(scope)) if scope["type"] == "http" else None
        if reason is None:
            await self._app(scope, receive, send)
            return
        body = {"detail": reason}
        await JSONResponse(body, status_code=HTTPStatus.FORBIDDEN)(scope, receive, send)

    def _refusal(self, request: Request) -> str | None:
        host = host_header_name(request.headers.get("host", ""))
        if host not in LOCAL_HOST_HEADERS | self._policy.allowed_hosts:
            return f"the mock does not answer to the host name {host!r}"
        return self._policy.cross_site_refusal(method=request.method, headers=request.headers)
