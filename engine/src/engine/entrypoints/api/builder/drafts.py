"""`/v1/builder/drafts*`: the one working copy per graph id, guarded by its revision (`ETag`,
`If-Match`; `DraftService`)."""

from http import HTTPStatus

from fastapi import APIRouter, Response

from engine.application.builder.results import Conflict, Missing
from engine.domain.graph_record import GraphDraft
from engine.entrypoints.api.builder.common import (
    ANY_REVISION,
    BAD,
    DEFAULT_ACTOR,
    DEFAULT_PAGE,
    MISSING,
    PREFIX,
    WRITE,
    Actor,
    BuilderServices,
    GraphId,
    IfMatch,
    Limit,
    PageCursor,
    etag,
    no_draft_to_match,
    not_found,
    page_cursor,
    page_token,
    parse_if_match,
    problem_responses,
)
from engine.entrypoints.api.builder.models import (
    CreateDraftRequest,
    DraftDeletedOut,
    DraftOut,
    DraftPage,
    DraftSummaryOut,
    SaveDraftRequest,
)
from engine.entrypoints.api.problems import (
    PRECONDITION_REQUIRED,
    failure,
    problem,
)


def add_draft_routes(router: APIRouter, services: BuilderServices) -> None:
    drafts = services.drafts

    @router.post(
        "/drafts",
        summary="Start the draft of a graph id (skeleton, or a copy of a version)",
        status_code=HTTPStatus.CREATED,
        response_model=DraftOut,
        responses=WRITE,
    )
    async def create_draft(
        body: CreateDraftRequest, response: Response, actor: Actor = DEFAULT_ACTOR
    ) -> DraftOut | Response:
        created = await drafts.create(
            body.graph_id, kind=body.kind, from_version=body.from_version, actor=actor
        )
        if not isinstance(created, GraphDraft):
            return failure(created)
        response.headers["Location"] = f"{PREFIX}/drafts/{created.graph_id}"
        return _draft(created, response)

    @router.get("/drafts", summary="Drafts by graph id, paged", responses=BAD)
    async def list_drafts(limit: Limit = DEFAULT_PAGE, cursor: PageCursor = None) -> DraftPage:
        page = await drafts.list_drafts(limit=limit, after=page_cursor(cursor))
        return DraftPage(
            items=[DraftSummaryOut.model_validate(draft) for draft in page.items],
            next_cursor=page_token(page.next_cursor),
        )

    @router.get(
        "/drafts/{graph_id}",
        summary="Read a draft (its revision is the ETag)",
        response_model=DraftOut,
        responses=MISSING,
    )
    async def get_draft(graph_id: GraphId, response: Response) -> DraftOut | Response:
        draft = await drafts.get(graph_id)
        if draft is None:
            return not_found(f"{graph_id} has no draft")
        return _draft(draft, response)

    @router.put(
        "/drafts/{graph_id}",
        summary="Save a draft (If-Match: its revision)",
        response_model=DraftOut,
        responses={
            **WRITE,
            **problem_responses(HTTPStatus.PRECONDITION_REQUIRED, HTTPStatus.PRECONDITION_FAILED),
        },
    )
    async def save_draft(
        graph_id: GraphId,
        body: SaveDraftRequest,
        response: Response,
        if_match: IfMatch = None,
        actor: Actor = DEFAULT_ACTOR,
    ) -> DraftOut | Response:
        if if_match is None:
            return problem(
                HTTPStatus.PRECONDITION_REQUIRED,
                "saving a draft needs If-Match with the revision you edited (its ETag)",
                code=PRECONDITION_REQUIRED,
            )
        matched = parse_if_match(if_match)
        if isinstance(matched, Response):
            return matched
        if isinstance(matched, int):
            revision = matched
        else:  # `*`: whatever revision the draft is at now (a race with another save is 409)
            current = await drafts.get(graph_id)
            if current is None:
                return no_draft_to_match(graph_id)
            revision = current.revision
        saved = await drafts.save(
            graph_id,
            spec=body.spec,
            layout=body.layout,
            scenarios=body.scenarios,
            expected_revision=revision,
            actor=actor,
        )
        if not isinstance(saved, GraphDraft):
            return failure(saved)
        return _draft(saved, response)

    @router.delete(
        "/drafts/{graph_id}",
        summary="Discard a draft (optionally If-Match: its revision)",
        response_model=DraftDeletedOut,
        responses={**WRITE, **problem_responses(HTTPStatus.PRECONDITION_FAILED)},
    )
    async def delete_draft(
        graph_id: GraphId, if_match: IfMatch = None, actor: Actor = DEFAULT_ACTOR
    ) -> DraftDeletedOut | Response:
        matched = parse_if_match(if_match) if if_match is not None else None
        if isinstance(matched, Response):
            return matched
        expected = matched if isinstance(matched, int) else None
        deleted = await drafts.delete(graph_id, expected_revision=expected, actor=actor)
        if isinstance(deleted, Missing) and matched == ANY_REVISION:
            return no_draft_to_match(graph_id)
        if isinstance(deleted, Conflict | Missing):
            return failure(deleted)
        return DraftDeletedOut.model_validate(deleted)


def _draft(draft: GraphDraft, response: Response) -> DraftOut:
    response.headers["ETag"] = etag(draft.revision)
    return DraftOut.model_validate(draft)
