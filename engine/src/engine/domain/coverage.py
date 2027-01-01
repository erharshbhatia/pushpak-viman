"""Values shared by graph analysis, scenario generation and coverage reporting."""

from dataclasses import dataclass
from enum import StrEnum

from engine.domain.values import JsonValue

type Scalar = bool | int | float | str | None
type ConstraintValue = Scalar | dict[str, JsonValue]


class CoverageCriterion(StrEnum):
    EDGES = "EDGES"
    SIMPLE_PATHS = "SIMPLE_PATHS"


class EdgeDriver(StrEnum):
    BUTTON = "BUTTON"
    TEXT = "TEXT"
    EVENT = "EVENT"
    TIMER = "TIMER"
    PROMPT_EXPIRY = "PROMPT_EXPIRY"
    TOOL_RESULT = "TOOL_RESULT"
    TOOL_ERROR = "TOOL_ERROR"
    GUARD = "GUARD"
    MODEL = "MODEL"


@dataclass(frozen=True, slots=True)
class EdgeRef:
    source: str
    target: str
    label: str

    @property
    def id(self) -> str:
        return f"{self.source}->{self.target}:{self.label}"


@dataclass(frozen=True, slots=True)
class Constraint:
    path: str
    operator: str
    value: ConstraintValue = None
    writer_node: str | None = None
    tool: str | None = None
    field: str | None = None


@dataclass(frozen=True, slots=True)
class PathStep:
    edge: EdgeRef
    driver: EdgeDriver
    constraints: tuple[Constraint, ...] = ()
    button: str | None = None
    source: str | None = None
    duration: str | int | None = None
    tool: str | None = None
    returned_fields: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class CoveragePath:
    id: str
    criterion: CoverageCriterion
    steps: tuple[PathStep, ...]
    nodes: tuple[str, ...]
    outcome: str | None = None
    intent: str | None = None


@dataclass(frozen=True, slots=True)
class CoverageSummary:
    covered_edges: int
    total_edges: int
    covered_nodes: int
    total_nodes: int
    uncovered_edges: tuple[str, ...]
    uncovered_nodes: tuple[str, ...]

    def to_json(self) -> dict[str, JsonValue]:
        return {
            "covered_edges": self.covered_edges,
            "total_edges": self.total_edges,
            "covered_nodes": self.covered_nodes,
            "total_nodes": self.total_nodes,
            "uncovered_edges": list(self.uncovered_edges),
            "uncovered_nodes": list(self.uncovered_nodes),
        }
