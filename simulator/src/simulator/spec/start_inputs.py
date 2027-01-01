"""`start_inputs:` on a root graph's scenario (graph-format §12).

The values the orchestrator would carry into the graph under test when the scenario's first
message starts it: each keyed by a name the graph `accepts`, with the source and origin the
fact records. The runtime checks them at start exactly as it checks the orchestrator's
(type, source, freshness), so a scenario cannot pass a value production would refuse.
"""

from pydantic import Field, JsonValue

from engine.domain.facts import CarriedFrom, FactSource
from simulator.spec.common import SpecModel


class StartInputSpec(SpecModel):
    value: JsonValue
    source: FactSource = FactSource.CUSTOMER
    """Values from the reading and the objective's details enter as `CUSTOMER`."""
    origin: CarriedFrom = CarriedFrom.READING
    ref: str | None = Field(default=None)
    """The turn, objective or run id the value came from (free text in a scenario)."""
