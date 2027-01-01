"""Why a preview traversal stopped, in plain words.

The runtime records the reason a traversal FAILED on its failing visit, in developer wording
("response 'tell' could not be rendered: UndefinedError: 'dict object' has no attribute
'status'"). The builder shows an author a code they can act on, one sentence, and the node;
the recorded reason stays available as `detail`.

This is the one failure model for previews: the session, the feed of the action that caused
it and the traversal report all carry it. A draft previewed with validation errors stops through the
same path, so its structural stops (a missing edge or node, an unbounded loop, ...) have codes here
too. `FailureCode` is the merged set:

| code | when | earlier draft name |
|---|---|---|
| `MESSAGE_NOT_WRITTEN` | a message, question or button label was not rendered | `MESSAGE_FAILED` |
| `ENDED_WITH_PROBLEM` | the graph reached its own `FAIL` node | `FAIL_NODE` |
| `PART_MISSING` | a subgraph version is not in the world | `GRAPH_MISSING` |
| `ENGINE_ERROR` | anything else (the reason is in `detail`) | `NODE_FAILED` |
| `EDGE_MISSING` | no edge for the way the node finished | |
| `NODE_MISSING` | an edge or `on_prompt_expired` leads to a missing node | |
| `POLICY_MISSING` | a `DECIDE` node names a policy the graph lacks | |
| `CONDITION_UNKNOWN` | a condition was UNKNOWN and there is no `unknown` edge | |
| `NO_BRANCH` | no branch of an edge matched | |
| `EXPRESSION_FAILED` | an expression or edge guard could not be evaluated | |
| `LOOP_LIMIT` | too many steps without a pause | |
| `PROMPT_EXPIRED` | a question expired with nowhere to go | |
| `VALUE_MISSING` | a node's setting had no usable value | |
| `UNEXPECTED_SIGNAL` | a waiting node was woken by something it cannot handle | |
| `NO_SYSTEM` | a node calls a system and none is connected | |

`tests/builder/previews/test_preview_failures.py` and `test_preview_errors.py` pin each
runtime reason form.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.application.builder.ports import FailedVisit
from engine.domain.traversal import Traversal, TraversalStatus
from engine.domain.visit import NodeVisit, VisitStatus
from engine.nodes.ports import NOT_RENDERED

FAIL_NODE = "FAIL"
"""The node type that ends a traversal on purpose with a problem (graph-format §6.4)."""


class FailureCode(StrEnum):
    MESSAGE_NOT_WRITTEN = "MESSAGE_NOT_WRITTEN"
    """A message, question or button label could not be written from its template."""
    ENDED_WITH_PROBLEM = "ENDED_WITH_PROBLEM"
    """The graph reached a `FAIL` node: it ended with a problem on purpose."""
    VALUE_MISSING = "VALUE_MISSING"
    """A node's setting had no usable value when it ran (unknown, or of the wrong kind)."""
    UNEXPECTED_SIGNAL = "UNEXPECTED_SIGNAL"
    """A waiting node was woken by something it cannot handle."""
    NO_SYSTEM = "NO_SYSTEM"
    """A node calls a system, and no system is connected in this world."""
    PART_MISSING = "PART_MISSING"
    """A subgraph version the traversal needs is not loaded."""
    EDGE_MISSING = "EDGE_MISSING"
    """The node has no edge for the way it finished (V016, V012 outcomes)."""
    NODE_MISSING = "NODE_MISSING"
    """An edge or `on_prompt_expired` leads to a node that does not exist (V002, V017)."""
    POLICY_MISSING = "POLICY_MISSING"
    """A `DECIDE` node names a policy the graph does not define."""
    CONDITION_UNKNOWN = "CONDITION_UNKNOWN"
    """A condition was `UNKNOWN` and the node has no `unknown` edge (V010)."""
    NO_BRANCH = "NO_BRANCH"
    """No branch of the edge matched."""
    EXPRESSION_FAILED = "EXPRESSION_FAILED"
    """An expression or edge guard could not be evaluated (V005, V006)."""
    LOOP_LIMIT = "LOOP_LIMIT"
    """Too many steps without a pause: an unbounded loop (V015)."""
    PROMPT_EXPIRED = "PROMPT_EXPIRED"
    """A question expired and the graph has nowhere to go (V017)."""
    ENGINE_ERROR = "ENGINE_ERROR"
    """Anything else: the reason is in `detail`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewFailure:
    traversal_id: UUID
    graph: str
    """`id@version` of the graph the failing node belongs to."""
    node_id: str
    node_type: str
    reason_code: FailureCode
    message: str
    """One plain sentence for the author (no ids, codes or template syntax)."""
    detail: str
    """The runtime's recorded reason, for "Details"."""
    at: datetime


_STRUCTURAL: tuple[tuple[str, FailureCode, str], ...] = (
    (
        "points to missing node",
        FailureCode.NODE_MISSING,
        "This node leads to a step that does not exist.",
    ),
    (
        "names missing node",
        FailureCode.NODE_MISSING,
        "This node leads to a step that does not exist.",
    ),
    (
        "names missing policy",
        FailureCode.POLICY_MISSING,
        "This decision uses a rule set the workflow does not define.",
    ),
    (
        "has no '",
        FailureCode.EDGE_MISSING,
        "This node has no next step for the way it finished.",
    ),
    (
        "is UNKNOWN",
        FailureCode.CONDITION_UNKNOWN,
        "A condition here could not be decided, and there is no path for “not known”.",
    ),
    (
        "no branch of edge",
        FailureCode.NO_BRANCH,
        "None of the paths out of this node matched.",
    ),
    (
        "expression failed",
        FailureCode.EXPRESSION_FAILED,
        "A formula at this node could not be worked out.",
    ),
    (
        "edge guard failed",
        FailureCode.EXPRESSION_FAILED,
        "A formula at this node could not be worked out.",
    ),
    (
        "VISIT_BUDGET_EXCEEDED",
        FailureCode.LOOP_LIMIT,
        "The workflow went round too many times without stopping for the customer.",
    ),
    (
        "PROMPT_EXPIRED",
        FailureCode.PROMPT_EXPIRED,
        "The customer did not answer in time, and the workflow has nowhere to go next.",
    ),
)
"""The runtime's structural stop reasons, checked after a message that could not
be written and before the looser `VALUE_MISSING` match (which also says UNKNOWN)."""

_MISSING_NAME = (
    re.compile(r"has no attribute '([^']+)'"),
    re.compile(r"'([^']+)' is undefined"),
)
_NO_TEXT = re.compile(r"has no (?:text|fallback) for ")
_NO_VALUE = re.compile(r"\bUNKNOWN\b|is not a (?:duration|positive integer|list)")


def failed_visit(
    traversal: Traversal, visits: Sequence[NodeVisit], *, reason: str | None = None
) -> FailedVisit | None:
    """Where and why `traversal` failed (None unless it is FAILED): its last FAILED visit,
    or its cursor when the runtime failed it outside a visit (the loop limit), with
    `reason` (its outcome's reason, when the caller knows it) as the reason."""
    if traversal.status is not TraversalStatus.FAILED:
        return None
    at = traversal.completed_at or traversal.updated_at
    visit = next((v for v in reversed(visits) if v.status is VisitStatus.FAILED), None)
    if visit is None:
        top = traversal.top
        return FailedVisit(
            traversal_id=traversal.id,
            graph=f"{top.graph_id}@{top.graph_version}",
            node_id=top.cursor,
            node_type="",
            reason=reason or "",
            at=at,
        )
    recorded = visit.result.get("reason")
    return FailedVisit(
        traversal_id=traversal.id,
        graph=f"{visit.graph_id}@{visit.graph_version}",
        node_id=visit.node_id,
        node_type=visit.node_type,
        reason=recorded if isinstance(recorded, str) else "",
        at=at,
    )


def explain(failed: FailedVisit) -> PreviewFailure:
    """The failure as the builder shows it."""
    code, message = _classify(failed.node_type, failed.reason)
    return PreviewFailure(
        traversal_id=failed.traversal_id,
        graph=failed.graph,
        node_id=failed.node_id,
        node_type=failed.node_type,
        reason_code=code,
        message=message,
        detail=failed.reason,
        at=failed.at,
    )


def _classify(node_type: str, reason: str) -> tuple[FailureCode, str]:
    if node_type == FAIL_NODE:
        said = f": {reason}" if reason else "."
        return FailureCode.ENDED_WITH_PROBLEM, f"The workflow ended here with a problem{said}"
    if NOT_RENDERED in reason:
        return FailureCode.MESSAGE_NOT_WRITTEN, _not_written(reason)
    for form, code, message in _STRUCTURAL:
        if form in reason:
            return code, message
    if "needs a tool gateway" in reason:
        return FailureCode.NO_SYSTEM, "No system is connected for this action."
    if "cannot accept" in reason:
        return (
            FailureCode.UNEXPECTED_SIGNAL,
            "This node was woken by something it cannot handle (for example an update while "
            "it waits for a timer).",
        )
    if "is not registered" in reason:
        return (
            FailureCode.PART_MISSING,
            "A reusable part this workflow uses is not available in this test.",
        )
    if _NO_VALUE.search(reason):
        return (
            FailureCode.VALUE_MISSING,
            "A setting of this node had no usable value when it ran.",
        )
    return FailureCode.ENGINE_ERROR, "Something went wrong at this node."


def _not_written(reason: str) -> str:
    what = "message"
    if reason.startswith("prompt "):
        what = "question"
    elif reason.startswith("option label "):
        what = "button label"
    if _NO_TEXT.search(reason):
        return f"The {what} could not be written: it has no text for this language or channel."
    for pattern in _MISSING_NAME:
        found = pattern.search(reason)
        if found is not None:
            return (
                f"The {what} could not be written: it reads “{found.group(1)}”, which has no "
                "value here."
            )
    return f"The {what} could not be written: its wording has a mistake."
