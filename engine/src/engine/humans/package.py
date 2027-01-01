"""The handoff package: what a person needs to take over a case.

Built in two parts. At handoff the `HANDOFF` node snapshots what only it can see — the
rendered summary, reason codes, graph position, and the frame's facts with provenance — and
the walker stores it with the task (`human_task.package`). When the task is viewed, the
humans use cases add the live history from storage: the frame stack, tool calls (including
`UNKNOWN` writes), recent customer turns with a mood line, and the task's thread
(`TaskView`). Pure: no I/O.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from engine.domain.facts import Fact
from engine.domain.values import JsonValue, encode_value


@dataclass(frozen=True, slots=True, kw_only=True)
class HandoffPosition:
    graph_id: str
    graph_version: int
    node_id: str
    frame_depth: int
    visit_seq: int


def fact_entry(fact: Fact, *, is_fresh: bool) -> dict[str, JsonValue]:
    provenance = fact.provenance
    return {
        "value": encode_value(fact.value),
        "source": provenance.source.value,
        "observed_at": provenance.observed_at.isoformat(),
        "tool_call_id": str(provenance.tool_call_id) if provenance.tool_call_id else None,
        "fresh": is_fresh,
    }


def handoff_snapshot(
    *,
    queue: str,
    reason_codes: tuple[str, ...],
    summary: str | None,
    problems: tuple[str, ...],
    position: HandoffPosition,
    facts: Mapping[str, Fact],
    freshness: Mapping[str, bool],
) -> dict[str, JsonValue]:
    """The package part stored at handoff. `problems` lists what could not be rendered or
    evaluated (the handoff itself never fails because of them)."""
    return {
        "queue": queue,
        "reason_codes": list(reason_codes),
        "summary": summary,
        "problems": list(problems),
        "position": {
            "graph_id": position.graph_id,
            "graph_version": position.graph_version,
            "node_id": position.node_id,
            "frame_depth": position.frame_depth,
            "visit_seq": position.visit_seq,
        },
        "facts": {
            slot: fact_entry(fact, is_fresh=freshness.get(slot, False))
            for slot, fact in sorted(facts.items())
        },
    }
