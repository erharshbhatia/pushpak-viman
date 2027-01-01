"""`/v1/builder/*`: the graph builder's HTTP API. Thin: each handler parses
the request, calls one builder service, and formats its result.

- Mounted only when `RE_BUILDER__ENABLED=true`, and only on a loopback bind host. Every
  request must come from a loopback peer, arrive on a loopback socket, carry no forwarding
  header and a local `Host`; every mutation must carry `X-Builder-Client`, a JSON body and no
  foreign `Origin` (no auth; `../local_only.py`).
- Errors are problem-JSON (`../problems.py`): a service's `Missing` is 404, `Conflict` 409,
  `Refused` 422 with its `RefusalCode` and diagnostics; an invalid request is 422
  `BAD_REQUEST`; a draft write without `If-Match` is 428; unknown paths are 404 and
  unknown methods 405, also as problems.
- Drafts carry their revision as `ETag: "<revision>"`; `PUT` needs `If-Match: "<revision>"`
  (quotes optional) or `*` (the draft exists), `DELETE` takes it optionally. A weak tag
  (`W/"3"`) fails the strong comparison, 412; a stale revision is 409.
- `X-Actor` (optional, default `local`) names who acts; it is recorded in the audit columns
  and `graph_event` rows.
"""

from http import HTTPStatus

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute

from engine.entrypoints.api.builder.authoring import (
    add_check_and_publish_routes,
    add_validation_routes,
)
from engine.entrypoints.api.builder.catalog import add_catalog_routes
from engine.entrypoints.api.builder.common import PREFIX, BuilderServices, etag, parse_revision
from engine.entrypoints.api.builder.connections import add_connection_routes
from engine.entrypoints.api.builder.coverage import add_coverage_routes
from engine.entrypoints.api.builder.drafts import add_draft_routes
from engine.entrypoints.api.builder.fixtures import add_fixture_routes
from engine.entrypoints.api.builder.graphs import add_graph_routes
from engine.entrypoints.api.builder.previews import add_preview_routes
from engine.entrypoints.api.builder.suggestions import add_suggestion_routes
from engine.entrypoints.api.builder.translate import add_translate_routes
from engine.entrypoints.api.local_only import LocalOnlyPolicy
from engine.entrypoints.api.problems import (
    METHOD_NOT_ALLOWED,
    NOT_FOUND,
    guarded_route,
    problem,
)

__all__ = [
    "PREFIX",
    "BuilderServices",
    "LocalOnlyPolicy",
    "create_builder_router",
    "etag",
    "parse_revision",
]

ANY_METHOD = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")


def create_builder_router(
    services: BuilderServices, policy: LocalOnlyPolicy | None = None
) -> APIRouter:
    """The router, guarded by `policy` (default: loopback hosts, no CORS origin, 2 MiB)."""
    router = APIRouter(
        prefix=PREFIX,
        tags=["builder"],
        route_class=guarded_route(policy if policy is not None else LocalOnlyPolicy()),
    )
    add_catalog_routes(router, services)
    add_graph_routes(router, services)
    add_draft_routes(router, services)
    add_validation_routes(router, services)
    add_check_and_publish_routes(router, services)
    add_coverage_routes(router, services)
    add_suggestion_routes(router, services)
    add_fixture_routes(router, services)
    add_preview_routes(router, services)
    add_connection_routes(router, services)
    add_translate_routes(router, services)
    add_fallback_route(router)
    return router


def add_fallback_route(router: APIRouter) -> None:
    """Last route: any other path or method under the prefix is a guarded 404 or 405
    problem (Starlette's own answers are plain JSON and skip the local-only guard)."""
    routes = [route for route in router.routes if isinstance(route, APIRoute)]

    async def fallback(request: Request) -> Response:
        path = request.url.path
        allowed = sorted(
            {
                method
                for route in routes
                if route.path_regex.match(path)
                for method in route.methods or ()
            }
        )
        if allowed:
            return problem(
                HTTPStatus.METHOD_NOT_ALLOWED,
                f"{request.method} is not allowed on {path}",
                code=METHOD_NOT_ALLOWED,
                headers={"Allow": ", ".join(allowed)},
            )
        return problem(HTTPStatus.NOT_FOUND, f"no builder API path {path}", code=NOT_FOUND)

    router.add_api_route(
        "/{path:path}", fallback, methods=list(ANY_METHOD), include_in_schema=False
    )
