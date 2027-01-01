"""The `engine-api` application factory: a FastAPI app from the routers bootstrap passes in.

Each route group is one module exposing `create_<name>_router(...)`; bootstrap
builds the use cases and calls `create_api_app` (`engine.bootstrap:create_engine_api` is the
uvicorn factory, port 8080 in the Procfile).
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

type Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


STATIC_PATH = "/chat"


@dataclass(frozen=True, slots=True, kw_only=True)
class CorsRule:
    """CORS for the paths under `prefix` (every path when empty). A request uses the rule
    with the longest matching prefix only; a rule without origins turns CORS off there."""

    prefix: str = ""
    origins: tuple[str, ...] = ()
    methods: tuple[str, ...] = ("GET", "POST")
    headers: tuple[str, ...] = ("Content-Type",)
    expose_headers: tuple[str, ...] = ()

    def matches(self, path: str) -> bool:
        return not self.prefix or path == self.prefix or path.startswith(self.prefix + "/")


def create_api_app(
    routers: Sequence[APIRouter],
    *,
    lifespan: Lifespan | None = None,
    static_dir: Path | None = None,
    cors_origins: Sequence[str] = (),
    cors_rules: Sequence[CorsRule] = (),
) -> FastAPI:
    """`static_dir` (a directory with `index.html`) is served at `/chat/` and `/` redirects
    there; `cors_origins` enables CORS for those origins only (dev; empty means off).
    `cors_rules` scope CORS by path prefix: the builder API passes its own, so the chat
    page's origins never reach `/v1/builder`."""
    app = FastAPI(title="Pushpak Viman engine API", lifespan=lifespan)
    rules = [CorsRule(origins=tuple(cors_origins)), *cors_rules]
    if any(rule.origins for rule in rules):
        app.add_middleware(ScopedCors, rules=rules)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    for router in routers:
        app.include_router(router)
    if static_dir is not None:
        app.mount(STATIC_PATH, StaticFiles(directory=static_dir, html=True), name="static")

        @app.get("/", include_in_schema=False)
        async def index() -> RedirectResponse:
            return RedirectResponse(f"{STATIC_PATH}/")

    return app


class ScopedCors:
    """ASGI middleware: Starlette's `CORSMiddleware` per path prefix (`CorsRule`)."""

    def __init__(self, app: ASGIApp, *, rules: Sequence[CorsRule]) -> None:
        self._app = app
        ordered = sorted(rules, key=lambda rule: len(rule.prefix), reverse=True)
        self._handlers: list[tuple[CorsRule, ASGIApp]] = [
            (rule, _cors(app, rule) if rule.origins else app) for rule in ordered
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for rule, handler in self._handlers:
                if rule.matches(scope["path"]):
                    await handler(scope, receive, send)
                    return
        await self._app(scope, receive, send)


def _cors(app: ASGIApp, rule: CorsRule) -> ASGIApp:
    return CORSMiddleware(
        app,
        allow_origins=list(rule.origins),
        allow_methods=list(rule.methods),
        allow_headers=list(rule.headers),
        expose_headers=list(rule.expose_headers),
    )
