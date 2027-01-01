"""Edges: `label: target` or `label: [{when, to}, …, {to}]` (graph-format §6.2)."""

from pydantic import Field, field_validator

from engine.graph.spec.common import SpecModel


class GuardedTarget(SpecModel):
    when: str | None = None
    to: str


type EdgeSpec = str | list[GuardedTarget]


def validate_edges(edges: dict[str, EdgeSpec]) -> dict[str, EdgeSpec]:
    """A guarded list needs a guard on every entry but the last, which is the default."""
    for label, spec in edges.items():
        if isinstance(spec, str):
            continue
        if not spec:
            raise ValueError(f"edge '{label}' has an empty list of targets")
        for index, target in enumerate(spec[:-1]):
            if target.when is None:
                raise ValueError(f"edge '{label}' entry {index} needs a 'when' guard")
        if spec[-1].when is not None:
            raise ValueError(f"edge '{label}' must end with an unguarded default entry")
    return edges


class EdgesMixin(SpecModel):
    edges: dict[str, EdgeSpec] = Field(default_factory=dict)

    @field_validator("edges")
    @classmethod
    def _check_edges(cls, value: dict[str, EdgeSpec]) -> dict[str, EdgeSpec]:
        return validate_edges(value)
