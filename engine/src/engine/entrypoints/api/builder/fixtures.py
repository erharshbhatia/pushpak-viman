from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path, Response

from engine.application.builder.fixtures import FixtureDraft
from engine.domain.test_fixture import TestFixture
from engine.entrypoints.api.builder.common import (
    BAD,
    DEFAULT_ACTOR,
    DEFAULT_PAGE,
    MISSING,
    WRITE,
    Actor,
    BuilderServices,
    IfMatch,
    Limit,
    PageCursor,
    etag,
    not_found,
    page_cursor,
    page_token,
    parse_if_match,
    problem_responses,
)
from engine.entrypoints.api.builder.models import (
    CreateFixtureRequest,
    DescribeFixtureRequest,
    FixtureOut,
    FixturePage,
    SaveFixtureRequest,
)
from engine.entrypoints.api.problems import PRECONDITION_REQUIRED, failure, problem

type FixtureId = Annotated[str, Path(min_length=1, max_length=128)]
PRECONDITIONS = problem_responses(HTTPStatus.PRECONDITION_REQUIRED, HTTPStatus.PRECONDITION_FAILED)


def add_fixture_routes(router: APIRouter, services: BuilderServices) -> None:
    fixtures = services.fixtures

    @router.get("/fixtures", summary="Stored fixtures by id, paged", responses=BAD)
    async def list_fixtures(limit: Limit = DEFAULT_PAGE, cursor: PageCursor = None) -> FixturePage:
        page = await fixtures.list(limit=limit, after=page_cursor(cursor))
        return FixturePage(
            items=[FixtureOut.model_validate(row) for row in page.items],
            next_cursor=page_token(page.next_cursor),
        )

    @router.post("/fixtures", response_model=FixtureOut, status_code=201, responses=WRITE)
    async def create_fixture(
        body: CreateFixtureRequest, response: Response, actor: Actor = DEFAULT_ACTOR
    ) -> FixtureOut | Response:
        row = await fixtures.create(body.id, _draft(body), actor=actor)
        return _view(row, response) if isinstance(row, TestFixture) else failure(row)

    @router.get("/fixtures/{fixture_id}", response_model=FixtureOut, responses=MISSING)
    async def get_fixture(fixture_id: FixtureId, response: Response) -> FixtureOut | Response:
        row = await fixtures.get(fixture_id)
        return _view(row, response) if row is not None else not_found("fixture was not found")

    @router.put(
        "/fixtures/{fixture_id}", response_model=FixtureOut, responses={**WRITE, **PRECONDITIONS}
    )
    async def update_fixture(
        fixture_id: FixtureId,
        body: SaveFixtureRequest,
        response: Response,
        if_match: IfMatch = None,
    ) -> FixtureOut | Response:
        revision = _revision(if_match)
        if isinstance(revision, Response):
            return revision
        row = await fixtures.update(fixture_id, _draft(body), revision=revision)
        return _view(row, response) if isinstance(row, TestFixture) else failure(row)

    @router.delete("/fixtures/{fixture_id}", status_code=204, responses={**WRITE, **PRECONDITIONS})
    async def delete_fixture(fixture_id: FixtureId, if_match: IfMatch = None) -> Response:
        revision = _revision(if_match)
        if isinstance(revision, Response):
            return revision
        result = await fixtures.delete(fixture_id, revision=revision)
        return Response(status_code=204) if result is None else failure(result)

    @router.post(
        "/fixtures:describe",
        response_model=FixtureOut,
        status_code=201,
        responses={**WRITE, **problem_responses(HTTPStatus.SERVICE_UNAVAILABLE)},
    )
    async def describe_fixture(
        body: DescribeFixtureRequest, response: Response, actor: Actor = DEFAULT_ACTOR
    ) -> FixtureOut | Response:
        if not fixtures.model_configured:
            return problem(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "no model is configured",
                code="model_not_configured",
            )
        row = await fixtures.describe(body.description, base=body.base, actor=actor)
        return _view(row, response) if isinstance(row, TestFixture) else failure(row)


def _revision(header: str | None) -> int | Response | None:
    if header is None:
        return problem(
            HTTPStatus.PRECONDITION_REQUIRED,
            "fixture writes need If-Match",
            code=PRECONDITION_REQUIRED,
        )
    matched = parse_if_match(header)
    return matched if isinstance(matched, (int, Response)) else None


def _draft(body: SaveFixtureRequest) -> FixtureDraft:
    return FixtureDraft(base=body.base, data=body.data, covers=tuple(body.covers))


def _view(row: TestFixture, response: Response) -> FixtureOut:
    response.headers["ETag"] = etag(row.revision)
    return FixtureOut.model_validate(row)
