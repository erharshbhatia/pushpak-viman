"""Result values the builder services return instead of raising (errors as values).

Each maps to one kind of API answer, so the HTTP router needs no knowledge of the
rules behind it:
- `Missing`: the addressed draft or version does not exist (404);
- `Conflict`: someone else changed it first, or the caller's revision is out of date (409);
- `Refused`: the request is well formed but a rule forbids it (422), with a `RefusalCode` a
  client can branch on and, for an invalid candidate, its diagnostics.
"""

from dataclasses import dataclass
from enum import StrEnum

from engine.graph.diagnostics import Diagnostic


class RefusalCode(StrEnum):
    REFUSED = "REFUSED"
    """A lifecycle rule (activate, retire); `reason` says which."""
    INVALID = "INVALID"
    """Validation found errors for the target environment (`diagnostics` lists them)."""
    NO_SCENARIOS = "NO_SCENARIOS"
    """The publish gate needs at least one scenario."""
    CHECK_MISSING = "CHECK_MISSING"
    """No scenario check ran on exactly this revision and content (none requested, or a
    later save made the last one stale)."""
    CHECK_PENDING = "CHECK_PENDING"
    """The check for this revision is still queued or running."""
    CHECK_FAILED = "CHECK_FAILED"
    """The check for this revision finished FAILED or ERROR."""
    NOT_ACTIVATABLE = "NOT_ACTIVATABLE"
    """Only root graphs have an active version; subgraphs are pinned (V012)."""
    KIND_MISMATCH = "KIND_MISMATCH"
    """The requested kind differs from the kind the graph id is stored with."""
    INTENT_CLASH = "INTENT_CLASH"
    """Activating would make two active root graphs declare the same intent."""
    PINNED_IN_SETTINGS = "PINNED_IN_SETTINGS"
    """The version is a special graph the conversation layer starts by its pinned ref
    (`RE_CONVERSATION__EMERGENCY_GRAPH` / `HANDOFF_GRAPH`); it cannot be retired."""
    NOT_PREVIEWABLE = "NOT_PREVIEWABLE"
    """A preview world cannot be built for this target: its graphs did not load,
    a subgraph target lacks a required input or a caller pinning it, or the `start` intent
    is not one the target serves."""
    PREVIEW_LIMIT = "PREVIEW_LIMIT"
    """Too many open previews in this process, or this preview used up its turns
    (`RE_BUILDER__PREVIEW_MAX_SESSIONS` / `PREVIEW_MAX_TURNS`)."""


@dataclass(frozen=True, slots=True)
class Refused:
    reason: str
    code: RefusalCode = RefusalCode.REFUSED
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class Conflict:
    reason: str


@dataclass(frozen=True, slots=True)
class Missing:
    reason: str
