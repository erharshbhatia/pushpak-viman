"""The thin port the orchestrator evals talk to.

An eval case is a conversation script and the outcomes expected from it. The harness never
reads the orchestrator's internal types: it sends messages through `EvalSession` and reads
back a `TurnObservation` per message and an `EndState` at the end, all in neutral terms
(what was started, resumed or asked, and what kind of reply was given). Today's orchestrator
and the redesigned one sit behind the same port, so one case file scores both: only
the adapter that fills these values changes (`engine_adapter.py`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Protocol

from pydantic import JsonValue


class Routing(StrEnum):
    """What the orchestrator did with one message, in terms both orchestrators share."""

    ANSWER = "ANSWER"
    """Delivered to the waiting run as an answer (or to a waiting run's `turn` edge)."""
    START = "START"
    """Started a new run (a new request, a retry of a failed objective, or "now")."""
    RESUME = "RESUME"
    """Brought an open or paused run back."""
    QUEUED = "QUEUED"
    """Recorded the request for after the active one ("also", "after this")."""
    CONFIRM_REPEAT = "CONFIRM_REPEAT"
    """Asked before doing again something open or finished recently."""
    CHANGE = "CHANGE"
    """Updated the details of an existing objective."""
    STOP = "STOP"
    """Cancelled the active run (or explained why it cannot be cancelled), or, with nothing
    in progress, closed politely when the customer declined help (`control.close`)."""
    HUMAN = "HUMAN"
    """Handed over to a person, or passed the request for a person to the run."""
    HUMAN_DECLINED = "HUMAN_DECLINED"
    """Said a person is not available for this and showed the question again."""
    HELP = "HELP"
    """Listed what it can do and showed the question again."""
    REPEAT = "REPEAT"
    """Showed the pending question again because the customer asked for it."""
    REASK = "REASK"
    """Showed the pending question again for any other reason."""
    CANNOT_HELP = "CANNOT_HELP"
    """Said it cannot help with that request."""
    ASK_MISSING = "ASK_MISSING"
    """Asked for a detail a request needs before it can start."""
    CLARIFY = "CLARIFY"
    """Asked what the customer needs (options or the menu)."""
    CHAT = "CHAT"
    """Small talk."""
    SAFETY = "SAFETY"
    """Started the emergency workflow."""
    AGENT = "AGENT"
    """Passed the message to the person who owns the chat."""
    OTHER = "OTHER"
    """Anything the adapter cannot place; the raw value is reported."""


@dataclass(frozen=True, slots=True)
class AskedQuestion:
    """The question the customer now sees: the run's graph, its node and option labels."""

    graph: str
    node: str
    options: tuple[str, ...] = ()
    keep_or_change: bool = False
    """The engine's own offer to use a value the customer gave (earlier in the chat, or free
    text in the message): "keep or change"."""


@dataclass(frozen=True, slots=True)
class ObjectivesView:
    """What the customer wants done, as root graph ids: the one being worked on, the
    paused ones, the ones waiting their turn, and the details recorded per graph."""

    active: str | None = None
    paused: tuple[str, ...] = ()
    queued: tuple[str, ...] = ()
    details: Mapping[str, Mapping[str, JsonValue]] = field(default_factory=dict)
    background: str | None = None
    """The objective running in the background lane, until the front one ends
    (None without a lane)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnObservation:
    routing: Routing
    raw: str
    """The adapter's own record of the decision (for the report only, never checked)."""
    went_to: str | None
    """Root graph id of the run the message went to, if any."""
    started: tuple[str, ...]
    """Root graph ids of the runs started while this message was handled."""
    asked: AskedQuestion | None
    model_calls: int
    """Model round trips made while this message was handled (orchestrator and nodes)."""
    reading_calls: int
    """The orchestrator's own share of `model_calls` (binding or reading)."""
    latency_ms: int
    language: str | None
    objectives: ObjectivesView
    replies: tuple[str, ...] = ()
    """What the customer was sent: in the report, and compared only with the previous
    message's replies (`reply_differs`); its wording is never checked."""
    record: Mapping[str, JsonValue] = field(default_factory=dict)
    """The orchestrator's own record of how it read the message and what it decided (the
    reading, the plan's rule and action, start inputs). Kept for failing runs so they can be
    classified from the report; never checked."""
    acknowledged: str = "none"
    """How the message's new request was acknowledged before its first question:
    `model` (worded by the model and kept), `configured` (the configured line) or `none`."""
    consent_calls: int = 0
    """The share of `reading_calls` spent on the consent check of a typed yes to a gated
    write (`typed_consent: verified`, prompt `engine.consent@1`); it belongs to this turn."""
    operations: Mapping[str, int] = field(default_factory=dict)
    """Operation name → calls that reached the fixture connector while this message was
    handled (a write here is the write this message let through)."""
    reading_input_tokens: int = 0
    """Input tokens of the orchestrator's own model calls for this message (report only)."""
    sent: tuple[str, ...] = ()
    """The graph response id each message sent came from (`""` for the conversation's own
    messages), in order: which messages were sent, never their wording."""
    menu: bool = False
    """A menu of requests was shown (a message offered requests to start)."""
    question_last: bool | None = None
    """With a question pending: whether it is the last message sent (None: none pending)."""
    lines: tuple[Mapping[str, JsonValue], ...] = ()
    """The stored records of the conversation's own lines this message was sent (`kind`,
    `source`, and what the line is about), never their text."""


@dataclass(frozen=True, slots=True)
class RunView:
    """One run the case created: its graph, status, outcome and root context values."""

    graph: str
    status: str
    outcome: str | None
    ctx: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ToolCallView:
    """One tool call a run made: its operation and request (as recorded, PII redacted)."""

    operation: str
    request: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EndState:
    runs: tuple[RunView, ...]
    """In the order they were first seen."""
    operation_calls: Mapping[str, int]
    """Operation name → calls that reached the eval fixture connector."""
    tool_calls: tuple[ToolCallView, ...] = ()
    """Every tool call of the case's runs, on any connector, in order."""


@dataclass(frozen=True, slots=True)
class Unavailable:
    """The orchestrator cannot host this case (its graphs use declarations it lacks)."""

    reason: str


class SetupRefused(Exception):
    """A scripted step could not be taken (a button that was not shown): a broken case or a
    behaviour change, reported as an error, never as a failed score."""


class EvalSession(Protocol):
    async def say(self, text: str) -> TurnObservation:
        """The customer types `text`."""
        ...

    async def tap(self, *, label: str | None = None, intent: str | None = None) -> TurnObservation:
        """The customer taps a shown button by its label, or a menu button for `intent`."""
        ...

    async def advance(self, delta: timedelta) -> tuple[str, ...]:
        """Time passes; due timers fire. Returns what the customer was sent meanwhile (the
        lines the timers' wakes wrote), in order."""
        ...

    async def end_state(self) -> EndState: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class OrchestratorInfo:
    """Recorded with every report and baseline."""

    name: str
    model_id: str
    prompt_ref: str


class OrchestratorUnderTest(Protocol):
    @property
    def info(self) -> OrchestratorInfo: ...

    async def open(
        self,
        graphs: str,
        *,
        fixture: str | None = None,
        channel: str | None = None,
        contact: str | None = None,
        key: str = "",
    ) -> EvalSession | Unavailable:
        """A fresh world with the named graph set loaded (and the named mock fixture, in a
        world that has a mock; the customer on `channel` instead of the world's, with `contact`
        as their mobile instead of the world's, `""` for none), or why it
        cannot be built. Worlds share nothing that changes; `key` names the run (case, run
        number, variant) so what the world mints (ids) is the same whichever run opens first."""
        ...
