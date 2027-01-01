"""Shared pieces of the builder routes: the services they call, parameter types, OpenAPI
error responses, `If-Match` parsing, paging tokens."""

from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated, Any, Literal

from fastapi import Header, Path, Query
from fastapi.responses import JSONResponse

from engine.application.builder.catalog import CatalogService
from engine.application.builder.checks import CheckService
from engine.application.builder.connections import ConnectionsService
from engine.application.builder.coverage import CoverageService
from engine.application.builder.drafts import DraftService
from engine.application.builder.exporting import GraphExporter
from engine.application.builder.fixtures import FixtureService
from engine.application.builder.lifecycle import GraphLifecycle
from engine.application.builder.previews import PreviewService
from engine.application.builder.publishing import PublishService
from engine.application.builder.suggestions import SuggestionService
from engine.application.builder.translation import TranslationService
from engine.application.builder.usage import UsageService
from engine.application.builder.validation import ValidationService
from engine.entrypoints.api.problems import (
    BAD_REQUEST,
    NOT_FOUND,
    PRECONDITION_FAILED,
    Problem,
    problem,
)
from engine.graph.tools import TargetEnvironment
from engine.persistence.ports.results import Cursor

PREFIX = "/v1/builder"
DEFAULT_ACTOR = "local"
ACTOR_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,63}$"
"""A short printable token: it lands in audit columns and logs, so no spaces or markup."""
DEFAULT_PAGE = 50
MAX_PAGE = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class BuilderServices:
    """What the router calls; bootstrap builds them over one registry, loader and notifier."""

    catalog: CatalogService
    drafts: DraftService
    validation: ValidationService
    checks: CheckService
    coverage: CoverageService
    suggestions: SuggestionService
    fixtures: FixtureService
    publishing: PublishService
    usage: UsageService
    lifecycle: GraphLifecycle
    exporter: GraphExporter
    previews: PreviewService
    """Preview sessions; refused when `RE_BUILDER__PREVIEW_WORLDS` is unset."""
    connections: ConnectionsService
    """Installed connectors, read only, and their reachability probe."""
    translation: TranslationService
    """Gemini drafts of message translations for the author to review."""
    default_target: TargetEnvironment
    """Validation target when a request names none (`RE_TOOLS__TARGET`)."""


def problem_responses(*statuses: HTTPStatus) -> dict[int | str, dict[str, Any]]:
    return {
        status.value: {"model": Problem, "content": {"application/problem+json": {}}}
        for status in statuses
    }


BAD = problem_responses(HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.FORBIDDEN)
MISSING = problem_responses(
    HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.FORBIDDEN
)
WRITE = problem_responses(
    HTTPStatus.NOT_FOUND,
    HTTPStatus.CONFLICT,
    HTTPStatus.UNPROCESSABLE_ENTITY,
    HTTPStatus.FORBIDDEN,
    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
)

type Actor = Annotated[
    str,
    Header(
        alias="X-Actor",
        pattern=ACTOR_PATTERN,
        description="Who acts (audit columns and events); default `local`.",
    ),
]
type GraphId = Annotated[str, Path(min_length=1, max_length=128)]
type Version = Annotated[int, Path(ge=1)]
type Limit = Annotated[int, Query(ge=1, le=MAX_PAGE)]
type PageCursor = Annotated[str | None, Query(max_length=512)]
type Env = Annotated[
    TargetEnvironment | None,
    Query(description="Validation target; omitted: the process's `RE_TOOLS__TARGET`."),
]
type IfMatch = Annotated[
    str | None,
    Header(
        alias="If-Match",
        max_length=32,
        description='The draft revision, as its `ETag` gave it (`"3"`), or `*` (it exists).',
    ),
]

ANY_REVISION: Literal["*"] = "*"


def parse_if_match(header: str) -> int | Literal["*"] | JSONResponse:
    """A draft revision, `*` (whatever revision exists), or the problem answering `header`.
    `If-Match` compares strongly (RFC 9110 §13.1.1): a weak tag never matches, 412."""
    text = header.strip()
    if text == ANY_REVISION:
        return ANY_REVISION
    if text.startswith("W/"):
        return problem(
            HTTPStatus.PRECONDITION_FAILED,
            f'If-Match {header!r} is a weak tag; drafts compare strongly (send the ETag, e.g. "3")',
            code=PRECONDITION_FAILED,
        )
    revision = parse_revision(text)
    return revision if revision is not None else bad_if_match(header)


def parse_revision(header: str) -> int | None:
    """The revision in an `If-Match` value: `"3"` or `3`; None if it is not one."""
    text = header.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    if not text.isdigit() or not text.isascii():
        return None
    revision = int(text)
    return revision if revision >= 1 else None


def etag(revision: int) -> str:
    return f'"{revision}"'


def page_cursor(token: str | None) -> Cursor | None:
    return Cursor(token) if token else None


def page_token(cursor: Cursor | None) -> str | None:
    return cursor.token if cursor is not None else None


def not_found(detail: str) -> JSONResponse:
    return problem(HTTPStatus.NOT_FOUND, detail, code=NOT_FOUND)


def no_draft_to_match(graph_id: str) -> JSONResponse:
    return problem(
        HTTPStatus.PRECONDITION_FAILED,
        f"If-Match: * but {graph_id} has no draft",
        code=PRECONDITION_FAILED,
    )


def bad_if_match(value: str) -> JSONResponse:
    return problem(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        f'If-Match {value!r} is not a draft revision (send the ETag, e.g. "3")',
        code=BAD_REQUEST,
    )
