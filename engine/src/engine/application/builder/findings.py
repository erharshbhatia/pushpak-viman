"""Findings from planned routes and observed simulator evidence."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    DiagnosisEvidence,
    DiagnosisStep,
    diagnose,
    edge_name,
    name_prose_references,
    node_name,
    route_difference,
    tool_name,
)
from engine.domain.traversal import TraversalStatus
from engine.domain.values import JsonValue


class FindingKind(StrEnum):
    UNDRIVABLE_PATH = "UNDRIVABLE_PATH"
    SCENARIO_ERROR = "SCENARIO_ERROR"
    UNHANDLED_TOOL_ERROR = "UNHANDLED_TOOL_ERROR"
    WAIT_NEVER_ENDS = "WAIT_NEVER_ENDS"
    LOOP_LIMIT = "LOOP_LIMIT"
    DUPLICATE_WRITE = "DUPLICATE_WRITE"
    NO_OUTCOME = "NO_OUTCOME"
    UNEXPECTED_END = "UNEXPECTED_END"


@dataclass(frozen=True, slots=True)
class Finding:
    kind: FindingKind
    node: str | None
    path_id: str | None
    message: str
    diagnosis: Diagnosis | None = None

    @property
    def explanation(self) -> Diagnosis:
        if self.diagnosis is not None:
            return self.diagnosis
        category = {
            FindingKind.UNDRIVABLE_PATH: DiagnosisCategory.NO_DRIVER,
            FindingKind.SCENARIO_ERROR: DiagnosisCategory.HARNESS_ERROR,
        }.get(self.kind)
        return diagnose(
            category or DiagnosisCategory(self.kind.value),
            step=DiagnosisStep(node=self.node) if self.node else None,
            evidence=DiagnosisEvidence(detail=self.message),
        )

    def to_json(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind.value,
            "node": self.node,
            "path_id": self.path_id,
            "message": name_prose_references(self.message),
            "diagnosis": self.explanation.model_dump(mode="json"),
        }


def undrivable(
    path_id: str,
    scenario: Mapping[str, JsonValue],
    reason: str | None,
    diagnosis: Diagnosis | None = None,
) -> Finding:
    generated = scenario.get("generated")
    edges = generated.get("edges") if isinstance(generated, dict) else None
    first = edges[0] if isinstance(edges, list) and edges else None
    node = first.partition("->")[0] if isinstance(first, str) else None
    return Finding(
        FindingKind.UNDRIVABLE_PATH,
        node,
        path_id,
        f"This route cannot be driven: {reason or 'no script is available'}.",
        diagnosis,
    )


def path_divergence(
    path_id: str,
    expected: Sequence[str],
    observed: Sequence[str],
    *,
    node_label: str | None = None,
    branch_evidence: str | None = None,
    branch_field: str | None = None,
    names: Mapping[str, str] | None = None,
) -> Finding | None:
    route = route_difference(expected, observed)
    index = route.diverged_at
    if index is None:
        return None
    planned = expected[index] if index < len(expected) else None
    taken = observed[index] if index < len(observed) else None
    node = (planned or taken or "").partition("->")[0]
    names = names or {}
    expected_exit = f"to reach {edge_name(planned, names)}" if planned else "the route to end"
    actual_exit = f"reached {edge_name(taken, names)}" if taken else "stopped"
    message = f"The route was expected {expected_exit}, but {actual_exit}."
    return Finding(
        FindingKind.UNEXPECTED_END,
        node,
        path_id,
        message,
        diagnose(
            DiagnosisCategory.UNEXPECTED_END
            if planned is None
            else DiagnosisCategory.ROUTE_DIVERGED
            if taken
            else DiagnosisCategory.ROUTE_STOPPED,
            why=branch_evidence or message,
            route=route,
            step=DiagnosisStep(
                node=node, node_label=node_label, expected_edge=planned, taken_edge=taken
            ),
            evidence=DiagnosisEvidence(detail=branch_evidence),
            target_detail=branch_field,
            names=names,
        ),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteObservation:
    path_id: str | None
    node: str | None = None
    status: TraversalStatus | None = None
    outcome: str | None = None
    stop_reason: str | None = None
    error: str | None = None
    failed_tool: str | None = None
    tool_error: str | None = None
    writes: tuple[tuple[str, str], ...] = ()
    error_diagnosis: Diagnosis | None = None
    names: Mapping[str, str] = field(default_factory=dict)


def unhandled_tool_error(observed: RouteObservation) -> Finding | None:
    if (
        observed.stop_reason == "VISIT_BUDGET_EXCEEDED"
        or observed.status is not TraversalStatus.FAILED
        or not observed.failed_tool
    ):
        return None
    message = f"The workflow failed after '{tool_name(observed.failed_tool)}' returned an error."
    return Finding(
        FindingKind.UNHANDLED_TOOL_ERROR,
        observed.node,
        observed.path_id,
        message,
        diagnose(
            DiagnosisCategory.UNHANDLED_TOOL_ERROR,
            why=message,
            step=DiagnosisStep(node=observed.node),
            evidence=DiagnosisEvidence(tool=observed.failed_tool, tool_error=observed.tool_error),
            names=observed.names,
        ),
    )


def classify(observed: RouteObservation) -> tuple[Finding, ...]:
    findings: list[Finding] = []

    def add(
        kind: FindingKind, message: str, node: str | None = None, tool: str | None = None
    ) -> None:
        location = node or observed.node
        diagnosis = diagnose(
            DiagnosisCategory(kind.value),
            why=message,
            step=DiagnosisStep(node=location),
            evidence=DiagnosisEvidence(tool=tool, detail=message),
            names=observed.names,
        )
        findings.append(Finding(kind, location, observed.path_id, message, diagnosis))

    if observed.error:
        findings.append(
            Finding(
                FindingKind.SCENARIO_ERROR,
                observed.node,
                observed.path_id,
                observed.error,
                observed.error_diagnosis,
            )
        )
    if observed.stop_reason == "VISIT_BUDGET_EXCEEDED":
        add(FindingKind.LOOP_LIMIT, "The runtime ended the traversal with VISIT_BUDGET_EXCEEDED.")
    elif failure := unhandled_tool_error(observed):
        findings.append(failure)
    if observed.status is not None and observed.status.is_waiting:
        add(FindingKind.WAIT_NEVER_ENDS, f"The script ended in state {observed.status}.")
    elif observed.error is None and observed.outcome is None:
        add(
            FindingKind.NO_OUTCOME,
            f"The final state was {observed.status or 'unknown'} but the outcome is unset.",
        )
    counts = Counter(tool for tool, _ in observed.writes)
    for tool, node in dict(observed.writes).items():
        if counts[tool] > 1:
            locations = ", ".join(
                f"'{node_name(place, observed.names)}'"
                for op, place in observed.writes
                if op == tool
            )
            add(
                FindingKind.DUPLICATE_WRITE,
                f"The traversal recorded {counts[tool]} calls to '{tool_name(tool)}' "
                f"at {locations}.",
                node,
                tool,
            )
    return tuple(findings)
