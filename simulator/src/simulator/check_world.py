"""Rows of a scenario-check world, and the standalone subgraph scenarios.

A check world stores published rows. Besides the stored dependencies it holds the candidate
(`checker.candidate_row`) and, for a standalone subgraph scenario (one with `input:`), the
generated harness root that runs the candidate with those inputs: the same root a subgraph
preview runs through (`engine.application.builder.preview_harness`), so "the
check passed" and "it worked in preview" mean the same world.

Standalone scenarios with the same `input` share one world factory (one preload); each still
runs in its own fresh world, as every scenario does.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from engine.application.builder.ports import InlineFixture, ScenarioReport, ScenarioStatus
from engine.application.builder.preview_harness import HARNESS_INTENT, harness_document
from engine.application.builder.results import Refused
from engine.conversation.payloads import intent_payload
from engine.domain.graph_record import GraphKindName, GraphStatus, PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.runtime.graphs import spec_checksum, spec_document
from simulator.driver import ActionFailed
from simulator.spec import Scenario
from simulator.spec.scenario import FixturePatch, FixtureRef

CHECK_PUBLISHER = "check"
HARNESS_FILE = "<harness root>"
HARNESS_START = intent_payload(HARNESS_INTENT)
"""The harness root's menu payload: pressing it starts the subgraph (Layer 1, no model)."""


def resolve_fixture(
    fixture: str | FixtureRef | FixturePatch | None,
    stored: Mapping[str, InlineFixture],
) -> str | InlineFixture | ActionFailed | None:
    if isinstance(fixture, FixturePatch):
        return InlineFixture(base=fixture.base, data=fixture.patch)
    if isinstance(fixture, FixtureRef):
        return stored.get(fixture.ref) or ActionFailed(
            f"stored fixture {fixture.ref!r} was not found"
        )
    return fixture


SUBGRAPH_START_INPUTS = (
    "`start_inputs:` gives a root graph values at start; a subgraph takes values "
    "from its caller, or standalone through `input:`"
)
ROOT_INPUT = (
    "`input:` runs a subgraph standalone; a root graph's scenario starts from the customer's "
    "messages (remove `input:`)"
)


@dataclass(frozen=True, slots=True)
class StandaloneGroup:
    """Standalone scenarios that share one `input` (and so one harness root)."""

    inputs: Mapping[str, JsonValue]
    scenarios: tuple[Scenario, ...]


def standalone_groups(scenarios: Sequence[Scenario]) -> list[StandaloneGroup]:
    """The scenarios with `input:`, grouped by equal inputs, in first-seen order."""
    groups: dict[str, list[Scenario]] = {}
    inputs: dict[str, Mapping[str, JsonValue]] = {}
    for scenario in scenarios:
        if scenario.input is None:
            continue
        key = json.dumps(scenario.input, sort_keys=True)
        groups.setdefault(key, []).append(scenario)
        inputs.setdefault(key, scenario.input)
    return [StandaloneGroup(inputs[key], tuple(members)) for key, members in groups.items()]


def check_row(
    spec: GraphSpec,
    *,
    kind: GraphKindName,
    now: datetime,
    scenarios: Sequence[JsonValue] = (),
) -> PublishedGraph:
    """A parsed graph as a published row of a check world (never a live row)."""
    document = spec_document(spec)
    return PublishedGraph(
        tenant_id=CHECK_PUBLISHER,
        graph_id=spec.graph.id,
        version=spec.graph.version,
        kind=kind,
        status=GraphStatus.PUBLISHED,
        checksum=spec_checksum(document),
        spec=document,
        published_at=now,
        published_by=CHECK_PUBLISHER,
        scenarios=tuple(scenarios),
    )


def harness_row(
    candidate: GraphSpec, installed: GraphRef, inputs: Mapping[str, JsonValue], *, now: datetime
) -> PublishedGraph | str:
    """The harness root that runs `candidate` (installed as `installed`) with `inputs`, or why
    the inputs do not fit its interface."""
    document = harness_document(candidate, installed, inputs)
    if isinstance(document, Refused):
        return document.reason
    parsed = parse_graph_spec(document, SourceMap.empty(HARNESS_FILE))
    if isinstance(parsed, list):
        return f"the harness root does not parse: {parsed[0].yaml_path}: {parsed[0].message}"
    return check_row(parsed, kind=GraphKindName.ROOT, now=now)


def error_report(scenario: Scenario, reason: str) -> ScenarioReport:
    """A scenario that could not run to a verdict (ERROR), with the reason."""
    return ScenarioReport(
        scenario_id=scenario.id,
        title=scenario.title,
        status=ScenarioStatus.ERROR,
        failures=(reason,),
    )
