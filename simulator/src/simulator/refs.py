"""Resolve `$` references in `event` entries from the current traversal's context.

`key: "$order.reference_id"` (or `$ctx.order.reference_id`) becomes the value the graph
stored, so a scenario can answer the exact reference the traversal created.
"""

from dataclasses import dataclass

from pydantic import JsonValue

from simulator.driver import ResolvedEvent
from simulator.probe import Missing, SimulationProbe
from simulator.spec import EventSpec, is_reference, reference_path


@dataclass(frozen=True, slots=True)
class UnresolvedReference:
    """A `$` reference whose context path is not set."""

    field: str
    reference: str

    @property
    def reason(self) -> str:
        path = reference_path(self.reference)
        return f"event {self.field} {self.reference}: ctx.{path} is not set"


async def resolve_event(
    event: EventSpec, probe: SimulationProbe
) -> ResolvedEvent | UnresolvedReference:
    key = await _resolve(event.key, probe)
    if isinstance(key, Missing):
        return UnresolvedReference("key", event.key)
    payload: dict[str, JsonValue] = {}
    for name, value in event.payload.items():
        resolved = await _resolve(value, probe)
        if isinstance(resolved, Missing):
            return UnresolvedReference(name, str(value))
        payload[name] = resolved
    return ResolvedEvent(
        source=event.source, key=_as_key(key), status=event.status, payload=payload, mode=event.mode
    )


async def _resolve(value: JsonValue, probe: SimulationProbe) -> JsonValue | Missing:
    if isinstance(value, str) and is_reference(value):
        return await probe.read_ctx(reference_path(value))
    return value


def _as_key(value: JsonValue) -> str:
    # Correlation keys are text on the wire, whatever type the context holds.
    return value if isinstance(value, str) else str(value)
