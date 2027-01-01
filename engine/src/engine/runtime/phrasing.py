"""Evidence capture for `LLM_PHRASED` responses at render time.

The walker renders a phrased response's fallback; the response composer phrases it
later, possibly after the frame that rendered it was popped. So the response's declared
evidence paths are read here, from the rendering frame's values and fact provenance, and
travel with the message (`RenderedMessage.phrasing`).
"""

from collections.abc import Mapping

from engine.domain.facts import Fact
from engine.domain.outcome import EvidenceItem, PhrasingInput
from engine.domain.values import encode_value
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.compiled import CompiledGraph, CompiledResponse


def phrasing_input(
    graph: CompiledGraph,
    response: CompiledResponse,
    variables: Mapping[str, Value | Unknown],
    facts: Mapping[str, Fact],
) -> PhrasingInput:
    """The instructions and the known evidence values of `response` (UNKNOWN ones are left
    out: a missing fact is never evidence)."""
    items: list[EvidenceItem] = []
    for path in response.spec.evidence:
        value = _resolve(variables, path)
        if isinstance(value, Unknown):
            continue
        parts = path.split(".")
        fact = facts.get(parts[1]) if len(parts) > 1 and parts[0] == "ctx" else None
        provenance = fact.provenance if fact is not None else None
        items.append(
            EvidenceItem(
                path=path,
                value=encode_value(value),
                source=provenance.source.value if provenance is not None else None,
                tool_call_id=provenance.tool_call_id if provenance is not None else None,
                observed_at=provenance.observed_at if provenance is not None else None,
            )
        )
    return PhrasingInput(
        graph=str(graph.ref), instructions=response.spec.instructions or "", evidence=tuple(items)
    )


def _resolve(variables: Mapping[str, Value | Unknown], path: str) -> Value | Unknown:
    head, *rest = path.split(".")
    current = variables.get(head, UNKNOWN)
    for part in rest:
        current = current.get(part, UNKNOWN) if isinstance(current, dict) else UNKNOWN
    return current
