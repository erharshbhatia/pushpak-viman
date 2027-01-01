"""Problem details (RFC 9457, `application/problem+json`) for the builder API.

Every error answer of `/v1/builder` has one shape: `type`, `title`, `status`, `detail`, and
for errors a client branches on, `code` and `diagnostics[]` (each `code`, `severity`,
`message`, `yaml_path`, `hint`). `ProblemRoute` applies it to invalid requests, oversized
bodies, unknown paths and methods, and failures too, and enforces the local-only rule
(`local_only.py`) before any handler runs.
"""

from collections.abc import Callable, Coroutine, Iterable, Mapping, Sequence
from http import HTTPStatus
from typing import Any, ClassVar, Literal

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException
from starlette.types import Message

from engine.application.builder.fixtures import FixtureDiagnostic
from engine.application.builder.results import Conflict, Missing, Refused
from engine.domain.values import JsonValue
from engine.entrypoints.api.local_only import (
    CLIENT_HEADER,
    PEER_HEADER,
    LocalOnlyPolicy,
    is_json,
)
from engine.graph.diagnostics import Diagnostic
from engine.observability.logging import get_logger

log = get_logger(__name__)

PROBLEM_JSON = "application/problem+json"
PROBLEM_TYPE = "about:blank"
"""No per-problem documentation pages: `code` is the machine-readable part."""

NOT_FOUND = "NOT_FOUND"
CONFLICT = "CONFLICT"
BAD_REQUEST = "BAD_REQUEST"
PRECONDITION_REQUIRED = "PRECONDITION_REQUIRED"
NOT_LOCAL = "NOT_LOCAL"
CROSS_SITE = "CROSS_SITE"
UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
TOO_LARGE = "TOO_LARGE"
METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
PRECONDITION_FAILED = "PRECONDITION_FAILED"
INTERNAL = "INTERNAL"


class DiagnosticOut(BaseModel):
    """One validation finding (graph-format §10; B001-B003 are the builder's own)."""

    model_config = ConfigDict(frozen=True)

    code: str
    severity: Literal["error", "warning"]
    message: str
    yaml_path: str
    hint: str | None = None

    @classmethod
    def of(cls, diagnostic: Diagnostic) -> "DiagnosticOut":
        if isinstance(diagnostic, FixtureDiagnostic):
            return FixtureDiagnosticOut(
                code=diagnostic.code,
                severity=diagnostic.severity.value,
                message=diagnostic.message,
                yaml_path=diagnostic.yaml_path,
                field=diagnostic.field or diagnostic.yaml_path,
                value=diagnostic.value,
                fixture=diagnostic.fixture,
            )
        return cls(
            code=diagnostic.code,
            severity=diagnostic.severity.value,
            message=diagnostic.message,
            yaml_path=diagnostic.yaml_path,
            hint=diagnostic.hint,
        )


class FixtureDiagnosticOut(DiagnosticOut):
    field: str
    value: JsonValue
    fixture: int | None = None


class Problem(BaseModel):
    """The error body of every `/v1/builder` answer that is not 2xx."""

    type: str = PROBLEM_TYPE
    title: str
    status: int
    detail: str
    code: str | None = None
    """`NOT_FOUND`, `CONFLICT`, `BAD_REQUEST`, `PRECONDITION_REQUIRED`, `PRECONDITION_FAILED`,
    `NOT_LOCAL`, `CROSS_SITE`, `UNSUPPORTED_MEDIA_TYPE`, `TOO_LARGE`, `METHOD_NOT_ALLOWED`,
    `INTERNAL`, or a `RefusalCode` (`INVALID`, `CHECK_MISSING`, `INTENT_CLASH`, ...) for a
    refused request."""
    diagnostics: list[FixtureDiagnosticOut | DiagnosticOut] | None = None


def problem(
    status: HTTPStatus,
    detail: str,
    *,
    code: str | None = None,
    diagnostics: Iterable[DiagnosticOut] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = Problem(
        title=status.phrase,
        status=status.value,
        detail=detail,
        code=code,
        diagnostics=list(diagnostics) if diagnostics is not None else None,
    )
    payload = body.model_dump(mode="json", exclude_none=True)
    for item, serialized in zip(
        body.diagnostics or (), payload.get("diagnostics", ()), strict=True
    ):
        if isinstance(item, FixtureDiagnosticOut):
            serialized.setdefault("value", None)
    return JSONResponse(
        payload,
        status_code=status.value,
        media_type=PROBLEM_JSON,
        headers=dict(headers) if headers is not None else None,
    )


def failure(result: Missing | Conflict | Refused) -> JSONResponse:
    """The answer for a service's result value: Missing 404, Conflict 409,
    Refused 422 with its `RefusalCode` and diagnostics."""
    match result:
        case Missing(reason=reason):
            return problem(HTTPStatus.NOT_FOUND, reason, code=NOT_FOUND)
        case Conflict(reason=reason):
            return problem(HTTPStatus.CONFLICT, reason, code=CONFLICT)
        case Refused(reason=reason, code=code, diagnostics=diagnostics):
            return problem(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                reason,
                code=code.value,
                diagnostics=[DiagnosticOut.of(d) for d in diagnostics],
            )


def invalid_request(errors: Sequence[Any]) -> JSONResponse:
    """422 for a body, query or header that does not parse; each error becomes a diagnostic
    at its location (`body.spec`, `header.if-match`, ...)."""
    diagnostics = [
        DiagnosticOut(
            code=BAD_REQUEST,
            severity="error",
            message=str(error.get("msg", "invalid value")),
            yaml_path=".".join(str(part) for part in error.get("loc", ())),
        )
        for error in errors
        if isinstance(error, dict)
    ]
    return problem(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "the request is not valid",
        code=BAD_REQUEST,
        diagnostics=diagnostics,
    )


type Handler = Callable[[Request], Coroutine[Any, Any, Response]]


class BodyTooLarge(HTTPException):
    """Raised by the capped `receive` once a body passes the limit. An `HTTPException`, so
    FastAPI's body reader passes it through instead of turning it into a 400."""

    def __init__(self) -> None:
        super().__init__(HTTPStatus.REQUEST_ENTITY_TOO_LARGE.value)


class ProblemRoute(APIRoute):
    """A route that enforces `policy` (the local-only rule) and answers every failure as a
    problem: 403 `NOT_LOCAL` for a request not from and addressed to this machine, 403
    `CROSS_SITE` for a mutation a web page could have forged, 415 for a mutation without a
    JSON body, 413 over `max_body_bytes`, 422 for an invalid request, and 500 `INTERNAL`
    (logged, no internals in the body) for anything a handler did not expect.

    The loopback checks are the second layer of the local-only rule: even
    if the server is bound wider than `RE_BUILDER__BIND_HOST` says, other machines get 403.
    `guarded_route(policy)` makes the route class for one policy."""

    policy: ClassVar[LocalOnlyPolicy] = LocalOnlyPolicy()

    def get_route_handler(self) -> Handler:
        handler = super().get_route_handler()
        policy = self.policy

        async def guarded(request: Request) -> Response:
            refused = refusal(policy, request)
            if refused is not None:
                return refused
            try:
                return await handler(capped(request, policy.max_body_bytes))
            except RequestValidationError as error:
                return invalid_request(error.errors())
            except BodyTooLarge:
                return too_large(policy.max_body_bytes)
            except HTTPException as error:  # FastAPI's own, e.g. a body that is not JSON
                status = HTTPStatus(error.status_code)
                return problem(
                    status,
                    str(error.detail),
                    code=BAD_REQUEST if status is HTTPStatus.BAD_REQUEST else None,
                    headers=error.headers,
                )
            except Exception:
                log.exception(
                    f"{policy.api}.api.failed", method=request.method, path=request.url.path
                )
                return problem(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    f"the {policy.api} API could not answer this request (see the engine-api log)",
                    code=INTERNAL,
                )

        return guarded


def guarded_route(policy: LocalOnlyPolicy) -> type[ProblemRoute]:
    """A `ProblemRoute` class enforcing `policy` (a router takes a route class, not one)."""

    class GuardedRoute(ProblemRoute):
        pass

    GuardedRoute.policy = policy
    return GuardedRoute


def refusal(policy: LocalOnlyPolicy, request: Request) -> Response | None:
    """The problem answering a request the policy refuses before any handler runs."""
    headers = request.headers
    server = request.scope.get("server")
    not_local = policy.refusal(
        peer=request.client.host if request.client is not None else None,
        server=str(server[0]) if server else None,
        headers=headers,
        peer_header_values=headers.getlist(PEER_HEADER),
    )
    if not_local is not None:
        return problem(HTTPStatus.FORBIDDEN, not_local, code=NOT_LOCAL)
    cross_site = policy.cross_site_refusal(method=request.method, headers=headers)
    if cross_site is not None:
        return problem(HTTPStatus.FORBIDDEN, cross_site, code=CROSS_SITE)
    if policy.needs_json(request.method) and not is_json(headers.get("content-type")):
        return problem(
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            f"a {policy.api} change needs a JSON body (Content-Type: application/json)"
            + (f" and the {CLIENT_HEADER} header" if policy.needs_client_header else ""),
            code=UNSUPPORTED_MEDIA_TYPE,
        )
    length = headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > policy.max_body_bytes:
        return too_large(policy.max_body_bytes)
    return None


def capped(request: Request, limit: int) -> Request:
    """`request` whose body reads raise `BodyTooLarge` past `limit` bytes (a chunked body
    has no `Content-Length` to check up front)."""
    received = 0
    receive = request.receive

    async def capped_receive() -> Message:
        nonlocal received
        message = await receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > limit:
                raise BodyTooLarge()
        return message

    return Request(request.scope, capped_receive)


def too_large(limit: int) -> JSONResponse:
    return problem(
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        f"the request body is over {limit} bytes (RE_BUILDER__MAX_BODY_BYTES)",
        code=TOO_LARGE,
    )
