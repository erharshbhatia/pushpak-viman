"""The conversation's own lines, worded about what the customer wants:
the start acknowledgement, and every line the conversation says about a request
(noted for after, already being worked on, back to it, shall we look at it, now turning to it,
stopped, cannot stop, still waiting, with the team, could not finish).

Each line has a configured plain fallback (`config/conversation/messages.<lang>.yaml`) that
names nothing internal; a fallback about another request names it by the intent's authored
`about` phrase when there is one. A `LinePhraser` words the lines of one moment
of a turn in one go; the production one asks the reading's models
(`engine.conversation.line_phraser`), and any line that fails a code check is replaced by its
fallback. The customer never sees an internal name: code rejects any worded line that contains
one (`internal_names`), or another request's menu label or `about` phrase, except the title of
the workflow the line's own requests belong to, their menu labels and `about` phrases, which
are the customer's plain words for them: a line names only the requests it is
given. The prompt keeps the engine's mechanics out of the words.

Lines about another request than the one in front (`LineAsk.about_others`) are worded on every
turn, taps included, and in the background listener; other lines are worded
only on turns a model read.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.graph.registry import GraphRegistry
from engine.routing.catalog import IntentEntry


class LineKind(StrEnum):
    """What a line is for; the prompt states each purpose."""

    START = "start"
    """The acknowledgement before a new request's first question."""
    CHANGED = "changed"
    """The acknowledgement of an earlier answer the customer changed, before the question that
    follows from it."""
    NOTED = "noted"
    ALREADY_NOTED = "already_noted"
    STILL_NEEDED = "still_needed"
    BACK_TO = "back_to"
    NEXT_PAUSED = "next_paused"
    NEXT_QUEUED = "next_queued"
    REPEAT_OPEN = "repeat_open"
    STOPPED = "stopped"
    CANNOT_STOP = "cannot_stop"
    WAITING = "waiting"
    WITH_TEAM = "with_team"
    WITH_TEAM_PERSON = "with_team_person"
    WITH_TEAM_STOP = "with_team_stop"
    FAILED = "failed"
    HAND_OVER = "handover"
    """The request that waited in the background comes to the front once the
    one before it ended; said before its held messages and its question."""


QUESTIONS = frozenset({LineKind.NEXT_PAUSED, LineKind.NEXT_QUEUED, LineKind.REPEAT_OPEN})
"""Kinds that are yes/no questions (the Yes/No buttons follow them)."""

ABOUT_OTHERS = frozenset(
    {
        LineKind.NOTED,
        LineKind.ALREADY_NOTED,
        LineKind.NEXT_PAUSED,
        LineKind.NEXT_QUEUED,
        LineKind.HAND_OVER,
    }
)
"""Kinds about another request than the one in front: worded on every turn."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Goal:
    """What the customer wants: the intent's description (never a menu label, which can be the
    title)."""

    about: str
    phrase: str | None = None
    """The intent's authored customer phrase (`intents[].about`), for plain fallback lines
    only; never given to a model."""
    graph: str | None = None
    """The id of the root graph that serves it (recorded with the line, never said)."""
    own: frozenset[str] = frozenset()
    """Names a line about this goal may say although they are refused elsewhere: the title of
    the workflow that serves it, the intent's menu label and its `about` phrase (casefolded)."""


def goal_of(entry: IntentEntry | None) -> Goal | None:
    if entry is None:
        return None
    own = (entry.title, entry.menu_label or "", entry.about or "")
    return Goal(
        about=" ".join(entry.description.split()),
        phrase=entry.about,
        graph=entry.graph_id,
        own=frozenset(n.strip().casefold() for n in own if n.strip()),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class LineAsk:
    kind: LineKind
    fallback: str
    """The configured plain line, sent when the line is not worded or fails a check."""
    goal: Goal | None = None
    understood: tuple[str, ...] = ()
    """START: what code took from the message for the request (masked labels); CHANGED: the
    answer the customer changed to."""
    switched: bool = False
    """START: the customer moved off something in progress for this request."""
    again: bool = False
    """START: another request of a kind the customer already had in this chat."""
    reason: str | None = None
    """WAITING: the wait's customer-safe reason."""
    also: tuple[Goal, ...] = ()
    """START, NOTED: the other requests this plan kept for after; the one line covers them
    (no separate noted line on a start)."""
    more: bool = False
    """START: the message asked for more than the reading keeps (`Reading.more_requests`); the
    line says the customer can ask for the rest once these are done."""

    def __post_init__(self) -> None:
        # A detail is said inside the line, never as a question of its own. A
        # free-text answer can be the customer's own question ("what is ...?"); its label is
        # copied as written, and a copied question mark made the line fail the `question`
        # check although it asked nothing. A question the model writes itself still fails.
        details = tuple(" ".join(d.replace("?", " ").split()) for d in self.understood)
        object.__setattr__(self, "understood", tuple(d for d in details if d))

    @property
    def about_others(self) -> bool:
        """A line about another request than the one in front: worded on every turn."""
        return self.kind in ABOUT_OTHERS or (
            self.kind is LineKind.START and (bool(self.also) or self.more)
        )

    @property
    def goals(self) -> tuple[Goal, ...]:
        """Every request the line is about: its own goal, then `also`."""
        return (*((self.goal,) if self.goal is not None else ()), *self.also)


@dataclass(frozen=True, slots=True, kw_only=True)
class LineRequest:
    tenant_id: str
    conversation_id: UUID
    turn_id: UUID | None
    """None for a background wake no customer message started (the listener)."""
    message: str
    """The customer's message (for tone only; never a source of facts)."""
    lines: tuple[LineAsk, ...]
    internal: frozenset[str]
    """Names the customer must never see (`internal_names`)."""
    timeout_s: float
    tone: tuple[str, ...] = ()
    """Configured hints on how to sound, from the message's mood signals."""


class LineRecord(BaseModel):
    """How one line was worded (stored with the turn's understanding; no text)."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: str
    source: Literal["model", "configured"]
    ms: int = 0
    failure: str | None = None
    problems: list[str] = Field(default_factory=list)
    """Check kinds the model's line failed (never its text)."""
    graph: str | None = None
    """The root graph id of the line's goal (for evals and traces; never said)."""
    also: list[str] = Field(default_factory=list)
    """Root graph ids of the kept requests the line covers (`LineAsk.also`)."""
    more: bool = False
    """The message held more requests than are kept (`LineAsk.more`)."""


def line_record(
    line: "LineAsk",
    source: Literal["model", "configured"],
    *,
    ms: int = 0,
    failure: str | None = None,
    problems: list[str] | None = None,
) -> LineRecord:
    """How `line` was worded, with what it was about (graph ids only; no text)."""
    return LineRecord(
        kind=line.kind.value,
        source=source,
        ms=ms,
        failure=failure,
        problems=problems or [],
        graph=line.goal.graph if line.goal is not None else None,
        also=[g.graph for g in line.also if g.graph is not None],
        more=line.more,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Worded:
    texts: tuple[str, ...]
    """One per asked line, in order."""
    records: tuple[LineRecord, ...]


class LinePhraser(Protocol):
    async def word(self, request: LineRequest) -> Worded:
        """Never raises for model behaviour: a failure gives the fallbacks."""
        ...


def configured(request: LineRequest, *, ms: int = 0, failure: str | None = None) -> Worded:
    return Worded(
        texts=tuple(line.fallback for line in request.lines),
        records=tuple(
            line_record(line, "configured", ms=ms, failure=failure) for line in request.lines
        ),
    )


class ConfiguredLines:
    """Implements `LinePhraser` with the configured lines and no model: lines that are not
    about another request on turns no model read (a tapped button), and tests and scenarios
    that script every model reading."""

    async def word(self, request: LineRequest) -> Worded:
        return configured(request)


_ID_LIKE = re.compile(r"[^A-Za-z ]")


def internal_names(graphs: GraphRegistry, entries: Iterable[IntentEntry]) -> frozenset[str]:
    """What a line must not say: every loaded graph's title and id, its node ids and response
    ids, the catalog's intent ids, and every intent's menu label and `about` phrase. An id that
    is a plain word ("start", "faq") is an ordinary word, not an internal name: only ids with a
    separator or a digit count. A line may still say the names its own goals allow
    (`Goal.own`, `refused_names`): so a line names only the requests it is given, never one the
    reading did not keep."""
    names: set[str] = set()
    for ref in graphs.refs():
        graph = graphs.get(ref)
        if graph is None:
            continue
        names.add(graph.spec.graph.title)
        names.update(_ids((graph.id, *graph.nodes, *graph.responses)))
    for entry in entries:
        names.update((entry.title, entry.menu_label or "", entry.about or ""))
        names.update(_ids((entry.intent, entry.graph_id)))
    return frozenset(n.strip().casefold() for n in names if n and n.strip())


def _ids(ids: Iterable[str]) -> list[str]:
    return [i for i in ids if _ID_LIKE.search(i)]


def names_in(text: str, names: frozenset[str]) -> bool:
    """`text` contains one of `names` as whole words (case ignored)."""
    folded = text.casefold()
    return any(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", folded) is not None
        for name in names
        if name in folded
    )


def refused_names(internal: frozenset[str], line: LineAsk) -> frozenset[str]:
    """The names `line` must not say: all of them but its own goals' workflow title, menu label
    and `about` phrase. Other requests' names, those of a request the reading
    did not keep included, and every id stay refused."""
    return internal - frozenset(name for goal in line.goals for name in goal.own)
