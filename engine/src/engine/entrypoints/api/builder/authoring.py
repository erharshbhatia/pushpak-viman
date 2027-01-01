"""`/v1/builder` validation, scenario checks and publish (`ValidationService`,
`CheckService`, `PublishService`)."""

from collections.abc import Mapping
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Response

from engine.application.builder.publishing import Published
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.application.builder.validation import ValidationReport
from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunKind
from engine.domain.values import JsonValue
from engine.entrypoints.api.builder.common import (
    BAD,
    DEFAULT_ACTOR,
    MISSING,
    PREFIX,
    WRITE,
    Actor,
    BuilderServices,
    Env,
    GraphId,
    Version,
    not_found,
)
from engine.entrypoints.api.builder.models import (
    CheckRequest,
    CheckRunOut,
    ExpressionCheckRequest,
    FieldCheckOut,
    JsonObject,
    PublishedOut,
    PublishRequest,
    ScenarioCheckRequest,
    TemplateCheckRequest,
    ValidateDocumentRequest,
    ValidateDraftRequest,
    ValidationOut,
)
from engine.entrypoints.api.problems import (
    DiagnosticOut,
    failure,
)
from engine.graph.diagnostics import Diagnostic
from engine.graph.tools import TargetEnvironment


def add_validation_routes(router: APIRouter, services: BuilderServices) -> None:
    validation = services.validation

    def target(env: TargetEnvironment | None) -> TargetEnvironment:
        return env if env is not None else services.default_target

    @router.post(
        "/drafts/{graph_id}/validate",
        summary="Validate a draft as its next version (body `{}`)",
        response_model=ValidationOut,
        responses=MISSING,
    )
    async def validate_draft(
        graph_id: GraphId, body: ValidateDraftRequest, env: Env = None
    ) -> ValidationOut | Response:
        report = await validation.validate_draft(graph_id, target=target(env))
        if isinstance(report, Missing):
            return failure(report)
        return _report(report)

    @router.post("/validate", summary="Validate an unsaved document", responses=BAD)
    async def validate_document(body: ValidateDocumentRequest, env: Env = None) -> ValidationOut:
        return _report(await validation.validate_document(body.document, target=target(env)))

    @router.post(
        "/validate/expression",
        summary="Check one guard or value",
        response_model=FieldCheckOut,
        responses=MISSING,
    )
    async def validate_expression(body: ExpressionCheckRequest) -> FieldCheckOut | Response:
        scope = await _scope(services, body.graph_id, body.document)
        if isinstance(scope, Missing):
            return failure(scope)
        return _checked(
            validation.validate_expression(
                body.source,
                document=scope,
                local_names=frozenset(body.local_names),
                yaml_path=body.yaml_path,
            )
        )

    @router.post(
        "/validate/template",
        summary="Check one response template",
        response_model=FieldCheckOut,
        responses=MISSING,
    )
    async def validate_template(body: TemplateCheckRequest) -> FieldCheckOut | Response:
        scope = await _scope(services, body.graph_id, body.document)
        if isinstance(scope, Missing):
            return failure(scope)
        return _checked(
            validation.validate_template(
                body.text,
                document=scope,
                local_names=frozenset(body.local_names),
                yaml_path=body.yaml_path,
            )
        )

    @router.post(
        "/validate/scenarios",
        summary="Check scenario syntax (needs a configured scenario checker)",
        response_model=FieldCheckOut,
        responses=BAD,
    )
    async def validate_scenarios(body: ScenarioCheckRequest) -> FieldCheckOut | Response:
        found = services.checks.validate_scenarios(body.scenarios)
        if isinstance(found, Refused):
            return failure(found)
        return _checked(found)


def add_check_and_publish_routes(router: APIRouter, services: BuilderServices) -> None:
    checks = services.checks

    @router.post(
        "/drafts/{graph_id}/checks",
        summary="Queue a scenario check of the draft's current revision (body `{}`)",
        status_code=HTTPStatus.ACCEPTED,
        response_model=CheckRunOut,
        responses=MISSING,
    )
    async def request_check(
        graph_id: GraphId,
        body: CheckRequest,
        response: Response,
        actor: Actor = DEFAULT_ACTOR,
    ) -> CheckRunOut | Response:
        run = (
            await checks.request_explore(graph_id, body.suggestion_ids, actor=actor)
            if body.kind is CheckRunKind.EXPLORE
            else await checks.request(graph_id, actor=actor, scenario_ids=body.scenario_ids)
        )
        if not isinstance(run, CheckRun):
            return failure(run)
        response.headers["Location"] = f"{PREFIX}/checks/{run.check_id}"
        return CheckRunOut.model_validate(run)

    @router.post(
        "/graphs/{graph_id}/versions/{version}/checks",
        summary="Run a stored version's own tests (body `{}`; never counts for a publish)",
        status_code=HTTPStatus.ACCEPTED,
        response_model=CheckRunOut,
        responses=MISSING,
    )
    async def request_version_check(
        graph_id: GraphId,
        version: Version,
        body: CheckRequest,
        response: Response,
        actor: Actor = DEFAULT_ACTOR,
    ) -> CheckRunOut | Response:
        if body.kind is not CheckRunKind.GATE:
            return failure(Refused("a version's tests run as a GATE check", RefusalCode.INVALID))
        run = await checks.request_version(
            graph_id, version, actor=actor, scenario_ids=body.scenario_ids
        )
        if not isinstance(run, CheckRun):
            return failure(run)
        response.headers["Location"] = f"{PREFIX}/checks/{run.check_id}"
        return CheckRunOut.model_validate(run)

    @router.get(
        "/checks/{check_id}",
        summary="A check's status and report",
        response_model=CheckRunOut,
        responses=MISSING,
    )
    async def get_check(check_id: UUID) -> CheckRunOut | Response:
        run = await checks.get(CheckRunId(check_id))
        if run is None:
            return not_found(f"no check {check_id}")
        return CheckRunOut.model_validate(run)

    @router.post(
        "/drafts/{graph_id}/publish",
        summary="Publish the draft as the next version (gated by validation and a passed check)",
        status_code=HTTPStatus.CREATED,
        response_model=PublishedOut,
        responses=WRITE,
    )
    async def publish(
        graph_id: GraphId, body: PublishRequest, response: Response, actor: Actor = DEFAULT_ACTOR
    ) -> PublishedOut | Response:
        result = await services.publishing.publish(
            graph_id,
            expected_revision=body.revision,
            target=body.env if body.env is not None else services.default_target,
            activate=body.activate,
            actor=actor,
            note=body.note,
        )
        if not isinstance(result, Published):
            return failure(result)
        response.headers["Location"] = f"{PREFIX}/graphs/{graph_id}/versions/{result.version}"
        return PublishedOut(
            ref=result.ref,
            version=result.version,
            checksum=result.checksum,
            activated=result.activated,
            previous_active=result.previous_active,
            warnings=[DiagnosticOut.of(d) for d in result.warnings],
        )


def _report(report: ValidationReport) -> ValidationOut:
    return ValidationOut(
        target=report.target,
        candidate=report.candidate,
        valid=report.is_valid,
        diagnostics=[DiagnosticOut.of(d) for d in report.diagnostics],
    )


def _checked(diagnostics: tuple[Diagnostic, ...]) -> FieldCheckOut:
    return FieldCheckOut(
        valid=not any(d.is_error for d in diagnostics),
        diagnostics=[DiagnosticOut.of(d) for d in diagnostics],
    )


async def _scope(
    services: BuilderServices, graph_id: str | None, document: JsonObject | None
) -> Mapping[str, JsonValue] | Missing | None:
    """The document an as-you-type check reads names from: the stored draft of `graph_id`, the
    unsaved `document`, or none."""
    if graph_id is None:
        return document
    draft = await services.drafts.get(graph_id)
    return draft.spec if draft is not None else Missing(f"{graph_id} has no draft")
