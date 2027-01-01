"""When somebody last did something in a traversal, read from its visits."""

from collections.abc import Iterable
from datetime import datetime

from engine.domain.visit import NodeVisit, VisitStatus
from engine.graph.spec.nodes.registry import node_spec_class

_EXPIRY_LABELS = frozenset({"timeout", "sla_breach"})
_PAUSED = frozenset({VisitStatus.YIELDED, VisitStatus.WAITING})


def active_until(visits: Iterable[NodeVisit]) -> datetime | None:
    """The end of the last visit that no expiry caused; `visits` are in visit order.

    An expired question or wait causes its own visit and every one after it, up to and including
    the next question or wait: nobody was there for any of them. None when no visit counts."""
    last: datetime | None = None
    after_expiry = False
    for visit in visits:
        after_expiry = after_expiry or _is_expiry(visit)
        if not after_expiry:
            last = visit.ended_at
        if visit.status in _PAUSED:
            after_expiry = False
    return last


def _is_expiry(visit: NodeVisit) -> bool:
    if visit.result.get("expired") is True:
        return True
    if visit.status is VisitStatus.FAILED:
        return visit.result.get("reason") == "PROMPT_EXPIRED"
    if visit.edge_label not in _EXPIRY_LABELS:
        return False
    # A tool call that took too long follows `timeout` too, but nothing expired there.
    spec = node_spec_class(visit.node_type)
    return spec is not None and (spec.ASKS_QUESTION or spec.IS_WAIT)
