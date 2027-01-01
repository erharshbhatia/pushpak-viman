"""Generate, review and accept non-gating scenario suggestions."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Response

from engine.application.builder.diagnosis import suggestion_diagnosis
from engine.domain.graph_record import GraphDraft
from engine.domain.graph_test_suggestion import TestSuggestion
from engine.entrypoints.api.builder.common import (
    DEFAULT_ACTOR,
    MISSING,
    WRITE,
    Actor,
    BuilderServices,
    GraphId,
    IfMatch,
    etag,
    parse_if_match,
    problem_responses,
)
from engine.entrypoints.api.builder.models import DraftOut, GenerateRequest, SuggestionOut
from engine.entrypoints.api.problems import PRECONDITION_REQUIRED, failure, problem


def add_suggestion_routes(router: APIRouter, services: BuilderServices) -> None:
    suggestions = services.suggestions

    @router.post(
        "/drafts/{graph_id}/suggestions:generate",
        response_model=list[SuggestionOut],
        responses=WRITE,
    )
    async def generate_suggestions(
        graph_id: GraphId,
        body: GenerateRequest,
        actor: Actor = DEFAULT_ACTOR,
    ) -> list[SuggestionOut] | Response:
        result = await suggestions.generate(
            graph_id,
            criterion=body.criterion,
            k=body.k,
            max_paths=body.max_paths,
            use_model=body.use_model,
            actor=actor,
        )
        if not isinstance(result, tuple):
            return failure(result)
        return [_view(row) for row in result]

    @router.get(
        "/drafts/{graph_id}/suggestions",
        response_model=list[SuggestionOut],
        responses=MISSING,
    )
    async def list_suggestions(graph_id: GraphId) -> list[SuggestionOut] | Response:
        result = await suggestions.list(graph_id)
        if not isinstance(result, tuple):
            return failure(result)
        return [_view(row) for row in result]

    @router.post(
        "/suggestions/{sid}:accept",
        response_model=DraftOut,
        responses={
            **WRITE,
            **problem_responses(
                HTTPStatus.PRECONDITION_REQUIRED,
                HTTPStatus.PRECONDITION_FAILED,
            ),
        },
    )
    async def accept_suggestion(
        sid: UUID,
        response: Response,
        if_match: IfMatch = None,
        actor: Actor = DEFAULT_ACTOR,
    ) -> DraftOut | Response:
        if if_match is None:
            return problem(
                HTTPStatus.PRECONDITION_REQUIRED,
                "accepting a suggestion needs If-Match with the draft revision",
                code=PRECONDITION_REQUIRED,
            )
        matched = parse_if_match(if_match)
        if isinstance(matched, Response):
            return matched
        result = await suggestions.accept(
            sid,
            revision=matched if isinstance(matched, int) else None,
            actor=actor,
        )
        if not isinstance(result, GraphDraft):
            return failure(result)
        response.headers["ETag"] = etag(result.revision)
        return DraftOut.model_validate(result)

    @router.post("/suggestions/{sid}:dismiss", response_model=SuggestionOut, responses=WRITE)
    async def dismiss_suggestion(sid: UUID) -> SuggestionOut | Response:
        result = await suggestions.dismiss(sid)
        return _view(result) if isinstance(result, TestSuggestion) else failure(result)


def _view(row: TestSuggestion) -> SuggestionOut:
    diagnosis = suggestion_diagnosis(row)
    return SuggestionOut.model_validate(row).model_copy(
        update={"diagnosis": diagnosis, "reason": diagnosis.headline if diagnosis else row.reason}
    )
