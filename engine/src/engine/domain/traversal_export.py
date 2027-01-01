"""What a connector is sent about every traversal on a schedule: the steps it reached, how it
stands or ended, and when; with its lookups, the messages no workflow took, and the mood signals
messages showed. Its active time leaves out waits that ran out.

It holds no customer details and no message text: a traversal is linked to its chat only by the
channel platform's session id. Totals are the receiver's to compute.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import TurnId


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedNode:
    """A node where the customer was asked, a write was made, or the traversal waited."""

    key: str
    """The node id; a subgraph's node is `<subgraph id>.<node id>`."""
    title: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedLookup:
    """One read of a backend, without what was asked or answered."""

    operation: str
    error_category: str | None
    """A `ToolErrorCategory`; None when it worked."""
    latency_ms: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedTraversal:
    traversal_id: TraversalId
    graph_id: str
    graph_version: int
    graph_title: str | None
    status: TraversalStatus
    outcome: str | None
    """The root `COMPLETE` outcome code; None unless the traversal completed."""
    handed_off: bool
    """A `HANDOFF` node opened a human task at least once, however the traversal ended."""
    started_at: datetime
    updated_at: datetime
    ended_at: datetime | None
    active_until: datetime | None
    """When the customer or the assistant last did something: `ended_at` without the time spent
    waiting for a reply or an event that never came. None before the first visit."""
    reply_due_at: datetime | None
    """When the pending question expires; only while `AWAITING_INPUT`."""
    turn_session_id: str | None
    """The channel platform's session of the turn that started the traversal."""
    channel: str | None
    language: str | None
    nodes: tuple[ExportedNode, ...]
    """In the order first reached, each once."""
    last_node_key: str | None
    """The one of `nodes` visited last."""
    lookups: tuple[ExportedLookup, ...] = ()
    """In call order."""


class UnhandledReason(StrEnum):
    NOT_UNDERSTOOD = "NOT_UNDERSTOOD"
    """The customer was asked which topic they meant, or shown the menu as not understood."""
    CANNOT_HELP = "CANNOT_HELP"
    """Understood, but no workflow serves it."""
    FAILED = "FAILED"
    """No model answered, or handling the message raised."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedUnhandledTurn:
    """An inbound message the assistant couldn't understand or help with; never its text."""

    turn_session_id: str | None
    channel: str
    received_at: datetime
    reason: UnhandledReason


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportedMood:
    """The accepted mood signals of one inbound message; never its text."""

    turn_session_id: str | None
    channel: str
    received_at: datetime
    signals: tuple[str, ...]
    """The configured signal names, at least one."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalExportPage:
    traversals: tuple[ExportedTraversal, ...]
    unhandled: tuple[ExportedUnhandledTurn, ...] = ()
    moods: tuple[ExportedMood, ...] = ()
    complete_until: datetime | None
    """Every change up to this time has now been sent; None while more pages follow."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalExportCursor:
    """How far one tenant's export has come (`traversal_export`)."""

    tenant_id: str
    next_run_at: datetime
    """When the next page is due; a claimed cursor holds its lease here."""
    sent_until: datetime | None = None
    """`updated_at` of the last traversal sent; None before the first page."""
    sent_id: TraversalId | None = None
    turns_sent_until: datetime | None = None
    """`processed_at` of the last inbound turn read; None before the first."""
    turns_sent_id: TurnId | None = None


type TraversalExportHook = Callable[[TraversalExportPage], Awaitable[None]]
"""Called by the worker, outside any unit of work, once per page. Returning means the page was
taken; raising means send it again later. A traversal is sent again whenever it changed, so the
receiver replaces what it has by `traversal_id`. An unhandled turn or a mood can come twice too: its
session, time and reason (or signal) tell it apart."""
