"""Preview sessions: chat with any stored version or the draft in an isolated
world, never through activation.

A preview is bound to one **target**: the open draft at its current revision (`DraftTarget`)
or any stored version, PUBLISHED or RETIRED, active or not (`VersionTarget`). What the target
was when the world was built is frozen in a `TargetSnapshot`: a draft is copied at creation
(its revision and `candidate_checksum`), and a later save never reaches a running world
(inside the world). `PreviewSession` is the session record the builder API
reports; it changes only by replacement (`touched`, `with_turn`).

These are pure values: the clock and ids come from the caller.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import NewType
from uuid import UUID

from engine.domain.graph_record import GraphKindName

PreviewId = NewType("PreviewId", UUID)

MAX_CLOCK_ADVANCE = timedelta(days=30)
"""The largest single move of a world's clock (`POST /previews/{id}/clock`)."""


class TargetKind(StrEnum):
    DRAFT = "draft"
    VERSION = "version"


class TestChatMode(StrEnum):
    PREVIEW = "preview"
    CONNECTED = "connected"


@dataclass(frozen=True, slots=True, kw_only=True)
class DraftTarget:
    """The open draft of `graph_id`; `revision`, when given, must be the current one."""

    graph_id: str
    revision: int | None = None

    @property
    def kind(self) -> TargetKind:
        return TargetKind.DRAFT


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionTarget:
    """A stored version of `graph_id` (PUBLISHED or RETIRED, active or not)."""

    graph_id: str
    version: int

    @property
    def kind(self) -> TargetKind:
        return TargetKind.VERSION


type PreviewTarget = DraftTarget | VersionTarget


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetSnapshot:
    """The target as the world holds it, fixed at creation."""

    kind: TargetKind
    graph_id: str
    graph_kind: GraphKindName
    installed_version: int
    """The version the target runs as in its world (`install_version_for` for a draft)."""
    version: int | None = None
    """VERSION targets: the stored version."""
    retired: bool = False
    """VERSION targets: the live row is RETIRED (the world stores a PUBLISHED copy)."""
    checksum: str | None = None
    """VERSION targets: the stored row's checksum."""
    revision: int | None = None
    """DRAFT targets: the draft revision copied."""
    candidate_checksum: str | None = None
    """DRAFT targets: `candidate_checksum(spec, scenarios)` of the copy."""
    base_version: int | None = None
    """DRAFT targets: the published version the draft started from, if any."""

    @property
    def installed_as(self) -> str:
        return f"{self.graph_id}@{self.installed_version}"

    @property
    def target_ref(self) -> str:
        """How the builder names what runs: `id@version`, or `id@draft:<revision>` for a
        draft copy (its installed version is not a stored version)."""
        if self.kind is TargetKind.DRAFT:
            return f"{self.graph_id}@draft:{self.revision}"
        return f"{self.graph_id}@{self.version}"

    def is_stale(self, current_revision: int | None, current_checksum: str | None) -> bool:
        """A DRAFT snapshot is stale once the live draft is gone or its revision or content
        differs from the copy; a VERSION snapshot never is (published rows are immutable)."""
        if self.kind is TargetKind.VERSION:
            return False
        return (current_revision, current_checksum) != (self.revision, self.candidate_checksum)


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewSession:
    """One open preview: its target, its world's contact and graphs, and its use."""

    preview_id: PreviewId
    target: TargetSnapshot
    channel: str
    fixture: str | None
    user_key: str
    graphs: tuple[str, ...]
    """Every `id@version` the world holds (target, neighbours, subgraphs, special graphs)."""
    active: tuple[str, ...]
    """The world's active root versions (`id@version`): what its routing offers."""
    notes: tuple[str, ...]
    created_at: datetime
    created_by: str
    last_used_at: datetime
    mode: TestChatMode = TestChatMode.PREVIEW
    turns: int = 0
    """Inbound turns sent so far (capped by `RE_BUILDER__PREVIEW_MAX_TURNS`)."""
    via: str | None = None
    """SUBGRAPH targets run through a stored caller (`id@version`), when one was chosen."""
    harness: str | None = None
    """SUBGRAPH targets run through the generated harness root (`id@version`), otherwise."""

    def expires_at(self, ttl: timedelta) -> datetime:
        return self.last_used_at + ttl

    def is_expired(self, now: datetime, ttl: timedelta) -> bool:
        """Idle for longer than `ttl` (the sweep ends it)."""
        return now >= self.expires_at(ttl)

    def touched(self, now: datetime) -> "PreviewSession":
        return replace(self, last_used_at=max(now, self.last_used_at))

    def with_turn(self, now: datetime) -> "PreviewSession":
        return replace(self.touched(now), turns=self.turns + 1)

    def turns_left(self, max_turns: int) -> int:
        return max(0, max_turns - self.turns)

    def ref_of(self, graph_id: str) -> str | None:
        """What runs for root graph `graph_id` in this world: the target's `target_ref`, the
        world's active version of another root, or None when the world does not route to it.
        """
        return ref_in_world(graph_id, self.target.graph_id, self.target.target_ref, self.active)


def ref_in_world(
    graph_id: str, target_graph_id: str, target_ref: str, active: tuple[str, ...]
) -> str | None:
    """What runs for root graph `graph_id` in a world whose target is `target_graph_id`
    (named `target_ref`) and whose active root versions are `active`."""
    if graph_id == target_graph_id:
        return target_ref
    return next((ref for ref in active if ref.partition("@")[0] == graph_id), None)


def clock_advance_refusal(delta: timedelta) -> str | None:
    """Why a world's clock cannot move by `delta`, or None: it moves forward only, at most
    `MAX_CLOCK_ADVANCE` at a time."""
    if delta <= timedelta(0):
        return "the clock moves forward only: give a duration greater than zero"
    if delta > MAX_CLOCK_ADVANCE:
        return f"the clock moves at most {MAX_CLOCK_ADVANCE.days}d at a time"
    return None
