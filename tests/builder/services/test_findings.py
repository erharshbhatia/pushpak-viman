import pytest

from engine.application.builder.findings import (
    FindingKind,
    RouteObservation,
    classify,
    path_divergence,
    undrivable,
)
from engine.domain.traversal import TraversalStatus


@pytest.mark.parametrize(
    ("observation", "kind"),
    [
        (RouteObservation(path_id="p", error="The scenario broke."), FindingKind.SCENARIO_ERROR),
        (
            RouteObservation(
                path_id="p",
                status=TraversalStatus.FAILED,
                failed_tool="tools.read",
            ),
            FindingKind.UNHANDLED_TOOL_ERROR,
        ),
        (
            RouteObservation(
                path_id="p",
                status=TraversalStatus.WAITING_EVENT,
            ),
            FindingKind.WAIT_NEVER_ENDS,
        ),
        (
            RouteObservation(
                path_id="p",
                stop_reason="VISIT_BUDGET_EXCEEDED",
            ),
            FindingKind.LOOP_LIMIT,
        ),
        (
            RouteObservation(
                path_id="p",
                writes=(("tools.write", "first"), ("tools.write", "second")),
            ),
            FindingKind.DUPLICATE_WRITE,
        ),
        (RouteObservation(path_id="p", status=TraversalStatus.COMPLETED), FindingKind.NO_OUTCOME),
    ],
)
def test_classify_route_observation(observation: RouteObservation, kind: FindingKind) -> None:
    assert any(finding.kind is kind and finding.path_id == "p" for finding in classify(observation))
    finding = next(finding for finding in classify(observation) if finding.kind is kind)
    diagnosis = finding.to_json()["diagnosis"]
    assert isinstance(diagnosis, dict)
    assert diagnosis["category"] == {
        FindingKind.SCENARIO_ERROR: "HARNESS_ERROR",
    }.get(kind, kind.value)
    assert isinstance(diagnosis["why"], str)
    assert diagnosis["why"] != diagnosis["headline"]


def test_undrivable_and_first_divergence_name_the_route() -> None:
    missing = undrivable("p", {"generated": {"edges": ["start->end:choice"]}}, "No fixture")
    assert (missing.kind, missing.node, missing.path_id) == ("UNDRIVABLE_PATH", "start", "p")
    assert "No fixture" in missing.message
    assert path_divergence("p", ["start->next:yes"], ["start->next:yes"]) is None
    divergent = path_divergence("p", ["start->next:yes"], ["start->end:no", "end->exit:next"])
    assert divergent is not None
    assert divergent.kind is FindingKind.UNEXPECTED_END
    assert divergent.node == "start"
    assert "'End' (No)" in divergent.message
    assert "'Exit' (Next)" not in divergent.message
    assert divergent.explanation.step is not None
    assert divergent.explanation.step.taken_edge == "start->end:no"
    continued = path_divergence("p", ["start->end:yes"], ["start->end:yes", "end->out:next"])
    assert continued is not None
    diagnosis = continued.to_json()["diagnosis"]
    assert isinstance(diagnosis, dict)
    assert diagnosis["category"] == "UNEXPECTED_END"
    assert "'Out' (Next)" in str(diagnosis["headline"])
