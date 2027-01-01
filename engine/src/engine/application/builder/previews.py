"""Preview sessions: chat with any stored version or the draft without activating anything. The
builder API's `/previews*` endpoints call this service.

- **create**: in one read-only unit of work on the live store, `PreviewPlanner` resolves the
  target and collects the world's graphs (nothing is written there); then the
  `PreviewWorlds` adapter builds the isolated world, which opens the conversation (and sends
  the `start` intent's menu choice). Refused when previews are not configured, without
  `GOOGLE_API_KEY` (a chat needs the binding agent), or past
  `max_sessions` (`PREVIEW_LIMIT`).
- **draft with errors**: only blocking errors refuse it (`preview_errors.py`);
  the others ride on the session as `draft_errors`, and the session's `failure` (below)
  names the node where the run stopped, and why.
- **get / list**: the session with `stale` computed now: a draft target whose live draft
  changed or was deleted since the copy is stale; the world keeps its copy.
- **conversation, turns, messages, events, clock, traversal report**: one action on the
  world under its lock; each touches the session, so the idle TTL counts from it. Inbound
  turns are capped at `max_turns` (`PREVIEW_LIMIT`).
- **end / sweep**: close one world now, or every world idle for longer than the TTL.
- **transcripts**: every feed an action returns is recorded in the preview's
  `TranscriptLog`; when the world closes (end, expiry, or shutdown) the log, completed by a
  final read, is saved once to the live store. `transcript` reads an open chat's log; `history`
  and `saved` read the saved ones; the sweep deletes those older than the retention. A save
  that fails is logged and never keeps a world open.
- **failures**: after every action the world's FAILED traversals are read; the view
  carries the latest one and the one the last action caused, in plain words
  (`preview_failures.explain`).

Apart from the transcript, nothing here writes the live engine store, moves an active
pointer, adds a graph version or touches the live registry. Ordinary previews use mock
connectors; explicitly selected connected tests use a separate configured port.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TypeVar, cast
from uuid import UUID

from engine.application.builder.checks import draft_checksum
from engine.application.builder.ports import (
    ConnectedTestWorlds,
    PreviewOptions,
    PreviewWorld,
    PreviewWorlds,
    TestChatWorld,
    WorldRefused,
    WorldSpec,
)
from engine.application.builder.preview_failures import PreviewFailure, explain
from engine.application.builder.preview_sessions import (
    BeforeClose,
    OpenPreview,
    PreviewLimits,
    PreviewSessions,
)
from engine.application.builder.preview_targets import (
    PlannedWorld,
    PreviewPlanner,
    PreviewRequest,
)
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.application.builder.transcripts import TranscriptLog
from engine.application.conversation_feed import Feed
from engine.application.traversal_report import TraversalReport
from engine.application.web_chat import TurnSent
from engine.domain.clock import Clock
from engine.domain.ids import IdGenerator
from engine.domain.preview import (
    PreviewId,
    PreviewSession,
    TargetKind,
    TestChatMode,
    clock_advance_refusal,
)
from engine.domain.test_chat_transcript import TestChatTranscript, TranscriptEnd
from engine.domain.traversal import TraversalId
from engine.graph.diagnostics import Diagnostic
from engine.observability.logging import get_logger, log_context
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)

T = TypeVar("T")

NOT_CONFIGURED = (
    "previews are not configured: set RE_BUILDER__PREVIEW_WORLDS to a `module:function` "
    "factory (e.g. simulator.preview:create)"
)
NO_MODEL_KEY = (
    "previews need GOOGLE_API_KEY: every chat turn can reach the binding agent (real Gemini)"
)
ENDED = "no preview {preview_id}: it ended or expired (previews end when engine-api restarts)"
NO_TRANSCRIPT = "no saved test chat {preview_id}: it is still open, was never saved, or was deleted"
FORGET_BATCH = 500
"""Transcripts past the retention deleted per sweep."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewView:
    """A session as the API reports it, `stale` computed at read time."""

    session: PreviewSession
    stale: bool
    current_revision: int | None
    clock_at: datetime
    expires_at: datetime
    turns_left: int
    model_calls: int
    failure: PreviewFailure | None = None
    """The latest traversal of the world that failed, and why."""
    new_failure: PreviewFailure | None = None
    """The failure the last action caused, if any (the feed shows it)."""
    draft_errors: tuple[Diagnostic, ...] = ()
    """A DRAFT target's validation errors that did not block the preview."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewStarted:
    view: PreviewView
    feed: Feed


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewTurn:
    sent: TurnSent
    view: PreviewView


@dataclass(frozen=True, slots=True, kw_only=True)
class ClockMoved:
    clock_at: datetime
    feed: Feed


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewConfig:
    configured: bool
    model_configured: bool
    options: PreviewOptions | None
    limits: PreviewLimits
    connected_configured: bool = False
    connected_channels: tuple[str, ...] = ()
    connected_tools: tuple[str, ...] = ()


class PreviewService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        planner: PreviewPlanner,
        worlds: PreviewWorlds | None,
        sessions: PreviewSessions,
        tenant_id: str,
        model_configured: bool,
        connected_worlds: ConnectedTestWorlds | None = None,
        transcript_retention: timedelta = timedelta(days=30),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._planner = planner
        self._worlds = worlds
        self._sessions = sessions
        self._tenant_id = tenant_id
        self._model_configured = model_configured
        self._connected_worlds = connected_worlds
        self._transcript_retention = transcript_retention

    @property
    def configured(self) -> bool:
        """A preview-world adapter is configured (without one, previews are refused)."""
        return self._worlds is not None

    @property
    def limits(self) -> PreviewLimits:
        return self._sessions.limits

    async def config(self) -> PreviewConfig:
        options = await self._worlds.options() if self._worlds is not None else None
        if options is not None:
            async with self._uow_factory() as uow:
                stored = await self._planner.stored_options(uow)
            stored_ids = {row.id for row in stored}
            options = replace(
                options,
                fixtures=(*(row for row in options.fixtures if row.id not in stored_ids), *stored),
            )
        connected_options = (
            await self._connected_worlds.options() if self._connected_worlds is not None else None
        )
        return PreviewConfig(
            configured=self._worlds is not None,
            model_configured=self._model_configured,
            options=options,
            limits=self.limits,
            connected_configured=self._connected_worlds is not None,
            connected_channels=connected_options.channels if connected_options is not None else (),
            connected_tools=connected_options.supported_tools
            if connected_options is not None
            else (),
        )

    # --- lifecycle --------------------------------------------------------------------------

    async def create(
        self, request: PreviewRequest, *, actor: str
    ) -> PreviewStarted | Missing | Conflict | Refused:
        adapter = self._connected_worlds if request.mode is TestChatMode.CONNECTED else self._worlds
        if adapter is None:
            if request.mode is TestChatMode.CONNECTED:
                return Refused("Connected backend tests are not enabled on this server")
            return Refused(NOT_CONFIGURED)
        if request.mode is TestChatMode.CONNECTED:
            if request.fixture is not None:
                return Refused("Connected backend tests do not accept mock fixtures")
            if not request.user_key or not request.user_key.strip():
                return Refused("Connected backend tests require an explicit customer channel key")
        if not self._model_configured:
            return Refused(NO_MODEL_KEY)
        async with self._sessions.slot() as room:
            if not room:
                return Refused(
                    f"{self.limits.max_sessions} previews are already open; end one first "
                    "(RE_BUILDER__PREVIEW_MAX_SESSIONS)",
                    RefusalCode.PREVIEW_LIMIT,
                )
            now = self._clock.now()
            async with self._uow_factory() as uow:
                planned = await self._planner.plan(uow, request, now=now)
                if isinstance(planned, PlannedWorld):
                    planned = replace(
                        planned, inline_fixture=await self._planner.fixture(uow, request.fixture)
                    )
            if not isinstance(planned, PlannedWorld):
                return planned
            if request.mode is TestChatMode.CONNECTED and planned.draft_errors:
                return Refused(
                    "Fix graph validation errors before starting a connected backend test",
                    RefusalCode.INVALID,
                    planned.draft_errors,
                )
            preview_id = PreviewId(self._ids.new())
            with log_context(preview_id=str(preview_id)):
                return await self._open(preview_id, request, planned, actor=actor, now=now)

    async def _open(
        self,
        preview_id: PreviewId,
        request: PreviewRequest,
        planned: PlannedWorld,
        *,
        actor: str,
        now: datetime,
    ) -> PreviewStarted | Refused:
        adapter = self._connected_worlds if request.mode is TestChatMode.CONNECTED else self._worlds
        assert adapter is not None
        spec = WorldSpec(
            preview_id=str(preview_id),
            rows=planned.rows,
            active=planned.active,
            installed_as=planned.snapshot.installed_as,
            channel=request.channel,
            start_at=now,
            fixture=request.fixture,
            inline_fixture=planned.inline_fixture,
            user_key=request.user_key,
            start_intent=planned.start_intent,
        )
        world = await adapter.open(spec)
        if isinstance(world, WorldRefused):
            return Refused(world.reason, world.code)
        try:
            feed = await world.start()
        except BaseException:
            await world.aclose()
            raise
        if isinstance(feed, WorldRefused):
            await world.aclose()
            return Refused(feed.reason, feed.code)
        session = PreviewSession(
            preview_id=preview_id,
            target=planned.snapshot,
            channel=request.channel,
            fixture=request.fixture,
            user_key=world.user_key,
            graphs=tuple(f"{row.graph_id}@{row.version}" for row in planned.rows),
            active=tuple(f"{gid}@{v}" for gid, v in sorted(planned.active.items())),
            notes=planned.notes,
            created_at=now,
            created_by=actor,
            last_used_at=now,
            mode=request.mode,
            via=planned.via,
            harness=planned.harness,
        )
        entry = await self._sessions.add(session, world, draft_errors=planned.draft_errors)
        if entry is None:
            return Refused("engine-api is shutting down; previews are closed")
        async with entry.lock:
            entry.transcript.record(feed)
            entry.observe(await world.failures())
        self._log(
            "preview.created",
            session,
            actor=actor,
            notes=list(planned.notes),
            draft_errors=len(planned.draft_errors),
        )
        return PreviewStarted(view=await self._view(entry), feed=feed)

    async def get(self, preview_id: PreviewId) -> PreviewView | Missing:
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        return await self._view(entry)

    async def list(self) -> list[PreviewView]:
        await self.sweep()
        return [await self._view(entry) for entry in self._sessions]

    async def end(self, preview_id: PreviewId, *, actor: str) -> PreviewId | Missing:
        entry = await self._sessions.end(preview_id, before_close=self._saver(TranscriptEnd.CLOSED))
        if entry is None:
            return Missing(ENDED.format(preview_id=preview_id))
        self._log("preview.ended", entry.session, actor=actor)
        return preview_id

    async def sweep(self) -> int:
        """End every preview idle for longer than the TTL; returns how many."""
        ended = 0
        for preview_id in self._sessions.expired(self._clock.now()):
            entry = await self._sessions.end(
                preview_id, before_close=self._saver(TranscriptEnd.EXPIRED)
            )
            if entry is not None:
                ended += 1
                self._log("preview.expired", entry.session, actor=entry.session.created_by)
        return ended

    async def aclose(self) -> None:
        await self._sessions.aclose(before_close=self._saver(TranscriptEnd.SHUTDOWN))

    # --- transcripts -------------------------------------------------------------

    async def transcript(self, preview_id: PreviewId) -> TestChatTranscript | Missing:
        """The open test chat's transcript so far (after the world settled)."""
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        read = await self._locked(
            entry, lambda world: world.messages(after=entry.transcript.cursor), observe=False
        )
        if isinstance(read, Missing):
            return read
        return self._transcript_of(entry, ended_at=None, reason=None)

    async def history(self, *, limit: int, after: Cursor | None = None) -> Page[TestChatTranscript]:
        """Saved test chats, newest first."""
        async with self._uow_factory() as uow:
            return await uow.test_chat_transcripts.list_for(
                self._tenant_id, limit=limit, after=after
            )

    async def saved(self, preview_id: PreviewId) -> TestChatTranscript | Missing:
        async with self._uow_factory() as uow:
            found = await uow.test_chat_transcripts.get(self._tenant_id, preview_id)
        if found is None:
            return Missing(NO_TRANSCRIPT.format(preview_id=preview_id))
        return found

    async def forget_old_transcripts(self) -> int:
        """Delete saved transcripts that ended more than the retention ago; returns how many."""
        cutoff = self._clock.now() - self._transcript_retention
        async with self._uow_factory() as uow:
            deleted = await uow.test_chat_transcripts.delete_ended_before(
                self._tenant_id, cutoff, limit=FORGET_BATCH
            )
            await uow.commit()
        if deleted:
            log.info("preview.transcripts_forgotten", count=deleted)
        return deleted

    def _saver(self, reason: TranscriptEnd) -> BeforeClose:
        async def save(entry: OpenPreview) -> None:
            # A transcript that cannot be read or saved must never keep the world open.
            try:
                entry.transcript.record(await entry.world.messages(after=entry.transcript.cursor))
            except Exception as error:
                self._log_failure("preview.transcript_read_failed", entry.session, error)
            try:
                transcript = self._transcript_of(entry, ended_at=self._clock.now(), reason=reason)
                async with self._uow_factory() as uow:
                    await uow.test_chat_transcripts.save(transcript)
                    await uow.commit()
                self._log(
                    "preview.transcript_saved",
                    entry.session,
                    end_reason=reason.value,
                    entries=len(transcript.entries),
                )
            except Exception as error:
                self._log_failure("preview.transcript_save_failed", entry.session, error)

        return save

    def _transcript_of(
        self, entry: OpenPreview, *, ended_at: datetime | None, reason: TranscriptEnd | None
    ) -> TestChatTranscript:
        session = entry.session
        return TestChatTranscript(
            preview_id=session.preview_id,
            tenant_id=self._tenant_id,
            mode=session.mode,
            target_kind=session.target.kind,
            graph_id=session.target.graph_id,
            target_ref=session.target.target_ref,
            active=session.active,
            channel=session.channel,
            fixture=session.fixture,
            created_by=session.created_by,
            started_at=session.created_at,
            ended_at=ended_at,
            end_reason=reason,
            turns=session.turns,
            entries=entry.transcript.as_json(),
        )

    # --- actions on a world -----------------------------------------------------------------

    async def open_conversation(self, preview_id: PreviewId, *, new: bool) -> Feed | Missing:
        return await self._act(preview_id, lambda world: world.open_conversation(new=new))

    async def send(
        self,
        preview_id: PreviewId,
        *,
        message_id: str,
        text: str | None,
        button: str | None,
        after: UUID | None,
    ) -> PreviewTurn | Missing | Refused:
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        max_turns = self.limits.max_turns

        async def counted(world: TestChatWorld) -> TurnSent | Refused:
            # Checked and counted under the world's lock, so concurrent sends cannot pass
            # the cap (one writer).
            if entry.session.turns_left(max_turns) == 0:
                return Refused(
                    f"this preview used its {max_turns} turns; start a new one "
                    "(RE_BUILDER__PREVIEW_MAX_TURNS)",
                    RefusalCode.PREVIEW_LIMIT,
                )
            turn = await world.send(message_id=message_id, text=text, button=button, after=after)
            if not turn.duplicate:
                entry.session = entry.session.with_turn(self._clock.now())
            return turn

        sent = await self._locked(entry, counted)
        if isinstance(sent, Missing | Refused):
            return sent
        self._log(
            "preview.turn", entry.session, duplicate=sent.duplicate, turns=entry.session.turns
        )
        return PreviewTurn(sent=sent, view=await self._view(entry))

    async def messages(self, preview_id: PreviewId, *, after: UUID | None) -> Feed | Missing:
        return await self._act(preview_id, lambda world: world.messages(after=after))

    async def post_event(
        self,
        preview_id: PreviewId,
        *,
        source: str,
        key: str | None,
        status: str,
        after: UUID | None,
    ) -> Feed | Missing | Refused:
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        if entry.session.mode is TestChatMode.CONNECTED:
            return Refused("Mock events are unavailable in connected backend tests")
        posted = await self._act(
            preview_id,
            lambda world: cast(PreviewWorld, world).post_event(
                source=source, key=key, status=status, after=after
            ),
        )
        if isinstance(posted, WorldRefused):
            return Refused(posted.reason, posted.code)
        if not isinstance(posted, Missing):
            current = self._sessions.get(preview_id)
            if current is not None:
                self._log("preview.event", current.session, source=source, status=status)
        return posted

    async def advance(
        self, preview_id: PreviewId, *, by: timedelta, after: UUID | None
    ) -> ClockMoved | Missing | Refused:
        refusal = clock_advance_refusal(by)
        if refusal is not None:
            return Refused(refusal, RefusalCode.REFUSED)
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        if entry.session.mode is TestChatMode.CONNECTED:
            return Refused("Connected backend tests use real time; clock changes are unavailable")
        feed = await self._locked(
            entry, lambda world: cast(PreviewWorld, world).advance(by, after=after)
        )
        if isinstance(feed, Missing):
            return feed
        self._log("preview.clock", entry.session, advance_s=by.total_seconds())
        return ClockMoved(clock_at=entry.world.clock_at, feed=feed)

    async def traversal(
        self, preview_id: PreviewId, traversal_id: TraversalId
    ) -> TraversalReport | Missing:
        report = await self._act(
            preview_id, lambda world: world.traversal_report(traversal_id), observe=False
        )
        if report is None:
            return Missing(f"no traversal {traversal_id} in preview {preview_id}")
        return report

    # --- helpers ----------------------------------------------------------------------------

    async def _act(
        self,
        preview_id: PreviewId,
        action: Callable[[TestChatWorld], Awaitable[T]],
        *,
        observe: bool = True,
    ) -> T | Missing:
        entry = await self._live(preview_id)
        if isinstance(entry, Missing):
            return entry
        return await self._locked(entry, action, observe=observe)

    async def _locked(
        self,
        entry: OpenPreview,
        action: Callable[[TestChatWorld], Awaitable[T]],
        *,
        observe: bool = True,
    ) -> T | Missing:
        """Run `action` alone on the world (one writer), and count it as use. Unless it only
        reads (`observe=False`), the world's failures are read after it."""
        preview_id = entry.session.preview_id
        with log_context(preview_id=str(preview_id)):
            async with entry.lock:
                if entry.closed:
                    return Missing(ENDED.format(preview_id=preview_id))
                result = await action(entry.world)
                _record(entry.transcript, result)
                if observe:
                    entry.observe(await entry.world.failures())
        entry.session = entry.session.touched(self._clock.now())
        return result

    async def _live(self, preview_id: PreviewId) -> OpenPreview | Missing:
        """The open preview, or Missing when it ended or idled past its TTL (ended now)."""
        entry = self._sessions.get(preview_id)
        if entry is None:
            return Missing(ENDED.format(preview_id=preview_id))
        if entry.session.is_expired(self._clock.now(), self.limits.ttl):
            ended = await self._sessions.end(
                preview_id, before_close=self._saver(TranscriptEnd.EXPIRED)
            )
            if ended is not None:
                self._log("preview.expired", entry.session, actor=entry.session.created_by)
            return Missing(ENDED.format(preview_id=preview_id))
        return entry

    async def _view(self, entry: OpenPreview) -> PreviewView:
        session = entry.session
        stale, current = False, session.target.revision
        if session.target.kind is TargetKind.DRAFT:
            async with self._uow_factory() as uow:
                draft = await uow.graph_drafts.get(self._tenant_id, session.target.graph_id)
            current = draft.revision if draft is not None else None
            checksum = draft_checksum(draft) if draft is not None else None
            stale = session.target.is_stale(current, checksum)
        return PreviewView(
            session=session,
            stale=stale,
            current_revision=current,
            clock_at=entry.world.clock_at,
            expires_at=session.expires_at(self.limits.ttl),
            turns_left=session.turns_left(self.limits.max_turns),
            model_calls=entry.world.model_calls,
            failure=explain(entry.failures[-1]) if entry.failures else None,
            new_failure=explain(entry.new_failure) if entry.new_failure else None,
            draft_errors=entry.draft_errors,
        )

    def _log_failure(self, event: str, session: PreviewSession, error: Exception) -> None:
        # Only the error type: a database error's text can carry the transcript's content.
        log.warning(event, preview_id=str(session.preview_id), error=type(error).__name__)

    def _log(self, event: str, session: PreviewSession, **fields: object) -> None:
        target = session.target
        log.info(
            event,
            preview_id=str(session.preview_id),
            target_kind=target.kind.value,
            target=target.graph_id,
            installed_as=target.installed_as,
            mode=session.mode.value,
            **fields,
        )


def _record(log: TranscriptLog, result: object) -> None:
    """Keep every feed an action returned."""
    if isinstance(result, Feed):
        log.record(result)
    elif isinstance(result, TurnSent):
        log.record(result.feed)
