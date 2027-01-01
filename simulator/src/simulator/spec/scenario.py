"""A scenario and the `tests.yaml` document that holds a graph's scenarios (graph-format §12)."""

from typing import Annotated, Self

from pydantic import Field, JsonValue, model_validator

from engine.domain.coverage import CoverageCriterion
from simulator.spec.checks import AssertSpec
from simulator.spec.common import SpecModel
from simulator.spec.script import ContactSpec, ScriptEntry
from simulator.spec.start_inputs import StartInputSpec

SCENARIO_ID = r"^[A-Za-z][A-Za-z0-9_.-]*$"


class GeneratedSpec(SpecModel):
    path_id: str
    criterion: CoverageCriterion
    edges: list[str] = Field(default_factory=list)
    data_change_edges: list[int] = Field(default_factory=list, exclude_if=lambda edges: not edges)
    """Zero-based planned edge indices that need a different result from a repeated read."""


class FixtureRef(SpecModel):
    ref: Annotated[str, Field(min_length=1)]


class FixturePatch(SpecModel):
    base: Annotated[str, Field(min_length=1)]
    patch: dict[str, JsonValue]


class Scenario(SpecModel):
    """One scripted conversation against the mock world, with its checks.

    `repeat` is how many consecutive passing runs the scenario needs (a scenario
    that flips between runs is a defect); `rengine sim run --repeat N` overrides it.
    """

    id: Annotated[str, Field(pattern=SCENARIO_ID)]
    title: Annotated[str, Field(min_length=1)]
    fixture: str | FixtureRef | FixturePatch | None = None
    """Mock fixture loaded before the run: a bundled id, or inline data."""
    input: dict[str, JsonValue] | None = None
    """A subgraph's scenario only: run the subgraph standalone through the generated harness
    root with these `interface.inputs` values (`{}` when it needs none), instead of through a
    stored caller."""
    start_inputs: dict[str, StartInputSpec] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """A root graph's scenario only: the start inputs (by accepted name) the graph under test
    receives when the scenario's messages start it. Left out of the stored
    scenario when unset."""
    contact: ContactSpec = Field(default_factory=ContactSpec)
    script: Annotated[list[ScriptEntry], Field(min_length=1)]
    assertion: AssertSpec | None = Field(default=None, alias="assert")
    repeat: Annotated[int, Field(ge=1)] = 1
    generated: GeneratedSpec | None = None

    @model_validator(mode="after")
    def _start_inputs_only_through_messages(self) -> Self:
        if self.start_inputs is not None and self.input is not None:
            raise ValueError(
                "`start_inputs:` is for a root graph's scenario and `input:` for a standalone "
                "subgraph's; use one"
            )
        return self


class TestSuite(SpecModel):
    """The contents of one `tests.yaml`."""

    __test__ = False  # a model, not a pytest test class

    scenarios: Annotated[list[Scenario], Field(min_length=1)]

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        seen: set[str] = set()
        for scenario in self.scenarios:
            if scenario.id in seen:
                raise ValueError(f"scenario id {scenario.id!r} is used twice")
            seen.add(scenario.id)
        return self

    def scenario(self, scenario_id: str) -> Scenario | None:
        return next((s for s in self.scenarios if s.id == scenario_id), None)
