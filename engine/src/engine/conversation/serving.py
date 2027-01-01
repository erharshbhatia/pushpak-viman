"""What an open run is serving so far, as the reading sees it.

The reading judges whether a request for a listed objective's intent is the same one again
or another of its kind (another account, item, reference, period: `Request.another`). An
objective's `details` hold only what the customer said when asking, often nothing, so the
reading is also shown the short values the objective's run holds: its declared `ctx` slots
that the customer gave or the enterprise returned (never a computed counter or flag), by
slot name, as short text. A slot the graph declares `pii` shows only the last characters of
a long single-token value (enough to tell one reference from another), else a placeholder.
This is model input only: it is never shown to the customer. Pure: no I/O, no model.
"""

from collections.abc import Mapping

from engine.domain.facts import FactSource
from engine.domain.traversal import Traversal
from engine.graph.registry import GraphRegistry
from engine.graph.spec.context import ContextSlotSpec

MAX_SERVING = 8
"""At most this many values per run (root frame first), to bound the reading's input."""
MAX_CHARS = 40
MAX_WORDS = 4
"""Short values only: a longer text (a link, an address, a message) says nothing about
which one the run is for and would only grow the input."""
SHOWN_TAIL = 4
MIN_MASKED = 8
"""A personal value shows its last `SHOWN_TAIL` characters only when it has at least
`MIN_MASKED` characters and no spaces (a reference or number); anything else personal is
`HIDDEN`."""
HIDDEN = "(given)"
_SOURCES = frozenset({FactSource.CUSTOMER, FactSource.ENTERPRISE})


def serving(traversal: Traversal, graphs: GraphRegistry) -> dict[str, str]:
    """The run's short customer or enterprise values by slot name, personal ones masked.
    A slot of a deeper frame does not hide the same name in an outer one."""
    found: dict[str, str] = {}
    for frame in traversal.frames:
        graph = graphs.get(f"{frame.graph_id}@{frame.graph_version}")
        declared: Mapping[str, ContextSlotSpec] = graph.spec.context if graph is not None else {}
        for name, fact in frame.ctx.items():
            if len(found) >= MAX_SERVING:
                return found
            slot = declared.get(name)
            if name in found or slot is None or slot.source not in _SOURCES:
                continue
            shown = shown_value(fact.value, pii=slot.pii)
            if shown is not None:
                found[name] = shown
    return found


def shown_value(value: object, *, pii: bool) -> str | None:
    """`value` as the reading may see it, or None when it is not a short text."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > MAX_CHARS or len(text.split()) > MAX_WORDS:
        return None
    if not pii:
        return text
    if len(text) >= MIN_MASKED and len(text.split()) == 1:
        return "…" + text[-SHOWN_TAIL:]
    return HIDDEN
