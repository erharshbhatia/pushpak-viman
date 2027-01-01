"""`PreviewSessions`: the open preview worlds of this `engine-api` process.

Worlds live in process memory only: a restart ends every preview. The holder is built by
bootstrap and held by the builder services (no module singleton). Each open preview has its
own `asyncio.Lock`, so turns, events, clock moves and reads on one world run one at a time
(one writer). Creation reserves a slot before the (slow) world is built, so
concurrent creates never pass `max_sessions`.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from engine.application.builder.ports import FailedVisit, TestChatWorld
from engine.application.builder.transcripts import TranscriptLog
from engine.domain.preview import PreviewId, PreviewSession
from engine.graph.diagnostics import Diagnostic


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewLimits:
    ttl: timedelta = timedelta(seconds=1800)
    max_sessions: int = 4
    max_turns: int = 200


@dataclass(slots=True, kw_only=True)
class OpenPreview:
    """One open preview: its session record (replaced on use), its world, and the
    traversals of the world that failed, as of the last action."""

    session: PreviewSession
    world: TestChatWorld
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False
    failures: tuple[FailedVisit, ...] = ()
    new_failure: FailedVisit | None = None
    """The latest failure the last action caused (None: it caused none)."""
    draft_errors: tuple[Diagnostic, ...] = ()
    """A DRAFT target's non-blocking validation errors, shown as warnings."""
    transcript: TranscriptLog = field(default_factory=TranscriptLog)
    """Every feed entry the world returned so far."""

    def observe(self, failures: tuple[FailedVisit, ...]) -> None:
        """Record the world's failures after an action."""
        self.new_failure = failures[-1] if len(failures) > len(self.failures) else None
        self.failures = failures


type BeforeClose = Callable[[OpenPreview], Awaitable[None]]


class PreviewSessions:
    def __init__(self, limits: PreviewLimits | None = None) -> None:
        self.limits = limits or PreviewLimits()
        self._open: dict[PreviewId, OpenPreview] = {}
        self._reserved = 0
        self._closing = False

    def __len__(self) -> int:
        return len(self._open)

    def __iter__(self) -> Iterator[OpenPreview]:
        return iter(list(self._open.values()))

    def get(self, preview_id: PreviewId) -> OpenPreview | None:
        return self._open.get(preview_id)

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[bool]:
        """Reserve room for one more preview while it is being built: yields False when the
        process already holds `max_sessions` (open or being built)."""
        if self._closing or len(self._open) + self._reserved >= self.limits.max_sessions:
            yield False
            return
        self._reserved += 1
        try:
            yield True
        finally:
            self._reserved -= 1

    async def add(
        self,
        session: PreviewSession,
        world: TestChatWorld,
        *,
        draft_errors: tuple[Diagnostic, ...] = (),
    ) -> OpenPreview | None:
        """Hold `world` for `session`; after `aclose` began, close it instead (None)."""
        if self._closing:
            await world.aclose()
            return None
        entry = OpenPreview(session=session, world=world, draft_errors=draft_errors)
        self._open[session.preview_id] = entry
        return entry

    async def end(
        self, preview_id: PreviewId, *, before_close: BeforeClose | None = None
    ) -> OpenPreview | None:
        """Remove and close one preview (waiting for an action in progress on it).
        `before_close` runs under the world's lock, after the last action and before the
        world closes (the transcript's final read)."""
        entry = self._open.pop(preview_id, None)
        if entry is None:
            return None
        async with entry.lock:
            entry.closed = True
            try:
                if before_close is not None:
                    await before_close(entry)
            finally:
                await entry.world.aclose()
        return entry

    def expired(self, now: datetime) -> list[PreviewId]:
        ttl = self.limits.ttl
        return [pid for pid, entry in self._open.items() if entry.session.is_expired(now, ttl)]

    async def aclose(self, *, before_close: BeforeClose | None = None) -> None:
        """End every preview (process shutdown); creates still running close their world
        on arrival. Every world is closed even when one fails; the failures are raised
        together afterwards."""
        self._closing = True
        failures: list[Exception] = []
        for preview_id in list(self._open):
            try:
                await self.end(preview_id, before_close=before_close)
            except Exception as error:
                failures.append(error)
        if failures:
            raise ExceptionGroup("preview worlds failed to close", failures)
