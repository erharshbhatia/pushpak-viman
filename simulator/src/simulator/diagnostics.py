"""Translate simulator failures into the builder's diagnosis contract."""

from collections.abc import Mapping

from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    DiagnosisCheck,
    DiagnosisEvidence,
    DiagnosisLocation,
    DiagnosisOutcome,
    DiagnosisStep,
    diagnose,
    name_references,
    node_name,
)
from engine.application.builder.findings import FindingKind
from engine.application.builder.ports import ScenarioStatus
from simulator.plain import check_parts, expectation_prose
from simulator.probe import Missing
from simulator.results import ScenarioRun
from simulator.spec import Scenario
from simulator.spec.scenario import FixturePatch, FixtureRef
from simulator.transcript import LineKind, TranscriptLine


def scenario_diagnosis(
    scenario: Scenario,
    run: ScenarioRun,
    *,
    status: ScenarioStatus,
    model_blocked: bool,
    names: Mapping[str, str] | None = None,
    fixture_label: str | None = None,
) -> Diagnosis | None:
    if status is ScenarioStatus.PASSED:
        return None
    names = names or {}
    first = run.failures[0] if run.failures else None
    step = DiagnosisStep(
        index=first.entry_index if first else None,
        entry_kind=first.entry_kind if first else None,
        node=first.node if first else None,
        location=DiagnosisLocation(file=first.location.file, line=first.location.line)
        if first and first.location
        else None,
    )
    evidence = DiagnosisEvidence(
        checks=tuple(
            DiagnosisCheck(check=check.check, expected=check.expected, actual=check.actual)
            for failure in run.failures
            for check in failure.checks
        ),
        detail=(first.detail or first.message) if first else None,
        transcript_tail=tuple(line.text for line in run.transcript.lines[-8:]),
    )
    divergence = next(
        (
            failure.diagnosis
            for failure in run.failures
            if failure.diagnosis and failure.diagnosis.route
        ),
        None,
    )
    related: Diagnosis | None = None
    if model_blocked:
        category = DiagnosisCategory.NEEDS_MODEL
    elif first and first.fixture_refused:
        category = DiagnosisCategory.INVALID_TEST_DATA
    elif status is ScenarioStatus.ERROR:
        category = DiagnosisCategory.HARNESS_ERROR
    elif tool_error := run.tool_failure or next(
        (
            item.explanation
            for item in run.findings
            if item.kind is FindingKind.UNHANDLED_TOOL_ERROR
        ),
        None,
    ):
        category = DiagnosisCategory.UNHANDLED_TOOL_ERROR
        related = tool_error
    elif (
        divergence
        and divergence.category is DiagnosisCategory.ROUTE_DIVERGED
        and divergence.route
        and scenario.generated
        and divergence.route.diverged_at in scenario.generated.data_change_edges
    ):
        related = divergence
        category = related.category
    elif first and first.entry_kind and not first.checks:
        category = DiagnosisCategory.ACTION_REFUSED
    elif divergence:
        if not evidence.checks or any(
            check.check in {"cursor", "status", "last_edge"} for check in evidence.checks
        ):
            related = divergence
            category = related.category
        else:
            category = DiagnosisCategory.EXPECTATION_MISMATCH
    elif evidence.checks:
        category = DiagnosisCategory.EXPECTATION_MISMATCH
    else:
        category = DiagnosisCategory.ACTION_REFUSED

    if related is not None and related.step is not None:
        step = related.step.model_copy(
            update={
                "index": step.index,
                "entry_kind": step.entry_kind,
                "location": step.location,
            }
        )
    if step.node and step.node in names:
        step = step.model_copy(update={"node_label": node_name(step.node, names)})
    if related is not None:
        evidence = evidence.model_copy(
            update={
                "tool": related.evidence.tool,
                "tool_error": related.evidence.tool_error,
                "detail": related.evidence.detail or evidence.detail,
            }
        )
    fixture = scenario.fixture
    fixture_name = (
        fixture.ref
        if isinstance(fixture, FixtureRef)
        else fixture.base or "inline fixture"
        if isinstance(fixture, FixturePatch)
        else fixture
    )
    if category is DiagnosisCategory.INVALID_TEST_DATA:
        fixture_name = fixture_name or "default fixture"
    failed_check = next((check for failure in run.failures for check in failure.checks), None)
    actual = failed_check.actual_value if failed_check else Missing.MISSING
    kind = check_parts(failed_check)[0] if failed_check else None
    action_kinds = {LineKind.USER, LineKind.EVENT, LineKind.ADVANCE}
    if category is DiagnosisCategory.EXPECTATION_MISMATCH and kind in {"says", "never_says"}:
        action_kinds.add(LineKind.CONTACT)
    else:
        action_kinds.add(LineKind.FAULT)
    prior_line = next(
        (
            line
            for line in reversed(run.transcript.lines)
            if line.kind in action_kinds
            and (
                step.index is None
                or (line.entry_index is not None and line.entry_index <= step.index)
            )
        ),
        None,
    )
    prior_action = prior_line.text if prior_line else None
    why = related.why if related else None
    if category is DiagnosisCategory.NEEDS_MODEL:
        why = (
            f"Handling {prior_action} needs a model, but GOOGLE_API_KEY is not set."
            if prior_action
            else None
        )
    if first and category in {
        DiagnosisCategory.ACTION_REFUSED,
        DiagnosisCategory.HARNESS_ERROR,
        DiagnosisCategory.INVALID_TEST_DATA,
    }:
        why = name_references(first.message, names, nodes=(step.node,) if step.node else ())
    prose = None
    if category is DiagnosisCategory.EXPECTATION_MISMATCH and failed_check:
        prose = expectation_prose(failed_check, names)
        at = f"At script entry {step.index + 1}" if step.index is not None else "At the final check"
        after = f", after {_action_words(prior_line)}" if prior_line else ""
        via = (
            " The workflow last went from "
            + name_references(run.edges_taken[-1], names, edges=run.edges_taken[-1:])
            + "."
            if run.edges_taken
            else ""
        )
        if kind == "says":
            window = "sent since that action" if prior_line else "sent so far"
            observation = f"the test looked for {failed_check.expected} in replies {window}"
        elif kind == "never_says":
            replies = ", ".join(map(repr, failed_check.observed_items))
            observation = f"the test found the forbidden text in the following reply: {replies}"
        else:
            observation = prose.observed
        why = f"{at}{after}, {observation}.{via}"
    diagnosis = diagnose(
        category,
        step=step,
        route=related.route if related else None,
        evidence=evidence,
        fixture=fixture_name,
        fixture_label=fixture_label,
        expectation_value=None if isinstance(actual, Missing) else actual,
        has_expectation_value=not isinstance(actual, Missing),
        expectation_prose=prose,
        why=why,
        subject=scenario.title,
        action_detail=prior_action,
        target_detail=related.fixes[0].target.check if related else None,
        names=names,
    )
    if category is DiagnosisCategory.UNHANDLED_TOOL_ERROR:
        return diagnosis.model_copy(update={"outcome": DiagnosisOutcome.FAILED})
    return diagnosis


def _action_words(line: TranscriptLine) -> str:
    text = line.text
    if line.kind is LineKind.USER:
        if text.startswith("[button: ") and text.endswith("]"):
            return f"the customer pressed {text[9:-1]!r}"
        if text.startswith("[attachment: ") and text.endswith("]"):
            return f"the customer sent the attachment {text[13:-1]!r}"
        return f"the customer sent {text!r}"
    if line.kind is LineKind.EVENT:
        return f"the test sent the event {text!r}"
    if line.kind is LineKind.ADVANCE:
        return f"the test advanced the clock by {text}"
    if line.kind is LineKind.CONTACT:
        return f"the test switched contact to {text!r}"
    return f"the test simulated {text!r}"
