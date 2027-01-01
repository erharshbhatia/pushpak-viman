"""`/v1/builder/previews*`: chat with any stored version or the draft in an isolated world. Thin:
parse, call `PreviewService`, format.

The routes live on the builder router, so the local-only guard, `X-Builder-Client` and JSON
on writes, the body limit and problem-JSON errors apply to them as to every builder route.
Without `RE_BUILDER__PREVIEW_WORLDS` ordinary preview creation is refused. Explicit connected
tests require the separate `RE_BUILDER__CONNECTED_TEST_WORLDS` adapter. Both keep
engine state in memory: after a restart, or once idle past the TTL, an id answers 404.

Transcripts: `GET /previews/{id}/transcript` reads an open test chat's whole
conversation; when the chat ends it is saved, and `GET /previews/history` and
`GET /previews/history/{id}` read the saved ones (kept `RE_BUILDER__TRANSCRIPT_RETENTION_DAYS`).
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response

from engine.application.builder.catalog_views import EventSourceInfo
from engine.application.builder.ports import PreviewOptions
from engine.application.builder.preview_failures import PreviewFailure, explain, failed_visit
from engine.application.builder.preview_targets import PreviewRequest
from engine.application.builder.previews import (
    ClockMoved,
    PreviewStarted,
    PreviewTurn,
    PreviewView,
)
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.application.builder.transcripts import readable_entries
from engine.application.conversation_feed import Feed, FeedEntry
from engine.application.traversal_report import TraversalReport
from engine.application.visit_values import shown, shown_mapping, visit_values
from engine.domain.preview import DraftTarget, PreviewId, PreviewSession, VersionTarget
from engine.domain.test_chat_transcript import TestChatTranscript
from engine.domain.traversal import TraversalId
from engine.entrypoints.api.builder.common import (
    BAD,
    DEFAULT_ACTOR,
    MISSING,
    PREFIX,
    WRITE,
    Actor,
    BuilderServices,
    Limit,
    PageCursor,
    page_token,
)
from engine.entrypoints.api.builder.preview_models import (
    ClockOut,
    ClockRequest,
    ConversationRequest,
    CustomerOut,
    DecisionOut,
    DraftTargetIn,
    EventSourceOptionOut,
    FixtureCoversOut,
    FixtureOut,
    FrameOut,
    ModelCallOut,
    PreviewChatFeed,
    PreviewChatMessage,
    PreviewCreateRequest,
    PreviewEndedOut,
    PreviewEventRequest,
    PreviewFailureOut,
    PreviewLimitsOut,
    PreviewListOut,
    PreviewMessageMeta,
    PreviewOptionsOut,
    PreviewSessionOut,
    PreviewStartedOut,
    PreviewTargetOut,
    PreviewTurnOut,
    PreviewTurnRequest,
    PreviewWorldOut,
    TestChatHistoryOut,
    TestChatSummaryOut,
    TestChatTranscriptOut,
    ToolCallOut,
    TranscriptMessage,
    TraversalOut,
    TraversalReportOut,
    VisitOut,
)
from engine.entrypoints.api.chat_models import chat_message
from engine.entrypoints.api.problems import BAD_REQUEST, DiagnosticOut, failure, problem
from engine.expr.functions import parse_duration
from engine.observability.logging import get_logger
from engine.persistence.ports.results import Cursor
from engine.response.composer_types import ButtonPayload, Choice

type PreviewPath = Annotated[UUID, Path(description="The preview id (`POST /previews`).")]
type After = Annotated[UUID | None, Query(description="Messages after this one (a cursor).")]
log = get_logger(__name__)

type RefOf = Callable[[str], str | None]
HISTORY_PAGE = 20


def add_preview_routes(router: APIRouter, services: BuilderServices) -> None:
    previews = services.previews

    @router.get(
        "/previews/options",
        summary="What a preview can be started with (fixtures, customers, events, limits)",
    )
    async def preview_options() -> PreviewOptionsOut:
        config = await previews.config()
        options = config.options or PreviewOptions(channels=())
        sources = {info.name: info for info in services.catalog.event_sources()}
        return PreviewOptionsOut(
            configured=config.configured,
            connected_configured=config.connected_configured,
            connected_channels=list(config.connected_channels),
            connected_tools=list(config.connected_tools),
            model_configured=config.model_configured,
            channels=list(options.channels),
            fixtures=[
                FixtureOut(
                    id=f.id,
                    title=f.title,
                    summary=f.summary,
                    covers=FixtureCoversOut(intents=list(f.intents), tools=list(f.tools)),
                )
                for f in options.fixtures
            ],
            customers=[
                CustomerOut(
                    fixture=c.fixture, user_key=c.user_key, label=c.label, summary=c.summary
                )
                for c in options.customers
            ],
            event_sources=[
                _event_source(e.name, e.statuses, sources.get(e.name))
                for e in options.event_sources
            ],
            limits=PreviewLimitsOut(
                ttl_s=config.limits.ttl.total_seconds(),
                max_sessions=config.limits.max_sessions,
                max_turns=config.limits.max_turns,
            ),
        )

    @router.post(
        "/previews",
        summary="Start a test chat (mock preview by default; connected tests require opt-in)",
        status_code=HTTPStatus.CREATED,
        response_model=PreviewStartedOut,
        responses=WRITE,
    )
    async def create_preview(
        body: PreviewCreateRequest, response: Response, actor: Actor = DEFAULT_ACTOR
    ) -> PreviewStartedOut | Response:
        started = await previews.create(_request(body), actor=actor)
        if not isinstance(started, PreviewStarted):
            return failure(started)
        session = _session(started.view)
        response.headers["Location"] = f"{PREFIX}/previews/{session.preview_id}"
        return PreviewStartedOut(
            **_feed(started.feed, started.view).model_dump(),
            preview_id=session.preview_id,
            target=session.target,
            stale=session.stale,
            session=session,
        )

    @router.get("/previews", summary="This process's open previews")
    async def list_previews() -> PreviewListOut:
        return PreviewListOut(items=[_session(view) for view in await previews.list()])

    # Declared before `/previews/{preview_id}` so `history` is never read as a preview id.
    @router.get(
        "/previews/history",
        summary="Saved test chats, newest first",
        response_model=TestChatHistoryOut,
        responses=BAD,
    )
    async def test_chat_history(
        limit: Limit = HISTORY_PAGE, cursor: PageCursor = None
    ) -> TestChatHistoryOut | Response:
        after = _uuid_cursor(cursor)
        if isinstance(after, Response):
            return after
        page = await previews.history(limit=limit, after=after)
        return TestChatHistoryOut(
            items=[_summary(row) for row in page.items], next_cursor=page_token(page.next_cursor)
        )

    @router.get(
        "/previews/history/{preview_id}",
        summary="One saved test chat with its whole conversation",
        response_model=TestChatTranscriptOut,
        responses=MISSING,
    )
    async def saved_test_chat(preview_id: PreviewPath) -> TestChatTranscriptOut | Response:
        found = await previews.saved(PreviewId(preview_id))
        if isinstance(found, Missing):
            return failure(found)
        return _transcript(found)

    @router.get(
        "/previews/{preview_id}",
        summary="A preview session (`stale` computed now)",
        response_model=PreviewSessionOut,
        responses=MISSING,
    )
    async def get_preview(preview_id: PreviewPath) -> PreviewSessionOut | Response:
        view = await previews.get(PreviewId(preview_id))
        if isinstance(view, Missing):
            return failure(view)
        return _session(view)

    @router.delete(
        "/previews/{preview_id}",
        summary="End a preview now (its world is closed)",
        response_model=PreviewEndedOut,
        responses=MISSING,
    )
    async def end_preview(
        preview_id: PreviewPath, actor: Actor = DEFAULT_ACTOR
    ) -> PreviewEndedOut | Response:
        ended = await previews.end(PreviewId(preview_id), actor=actor)
        if isinstance(ended, Missing):
            return failure(ended)
        return PreviewEndedOut(preview_id=ended)

    @router.post(
        "/previews/{preview_id}/conversation",
        summary="Open the conversation again (`new` closes the open one first)",
        response_model=PreviewChatFeed,
        responses=WRITE,
    )
    async def open_conversation(
        preview_id: PreviewPath, body: ConversationRequest
    ) -> PreviewChatFeed | Response:
        feed = await previews.open_conversation(PreviewId(preview_id), new=body.new)
        return await _feed_or_failure(services, preview_id, feed)

    @router.post(
        "/previews/{preview_id}/turns",
        summary="Send one customer message (idempotent on `message_id`)",
        response_model=PreviewTurnOut,
        responses=WRITE,
    )
    async def send_turn(
        preview_id: PreviewPath, body: PreviewTurnRequest
    ) -> PreviewTurnOut | Response:
        turn = await previews.send(
            PreviewId(preview_id),
            message_id=body.message_id,
            text=body.text,
            button=body.button,
            after=body.after,
        )
        if not isinstance(turn, PreviewTurn):
            return failure(turn)
        return PreviewTurnOut(
            **_feed(turn.sent.feed, turn.view).model_dump(),
            duplicate=turn.sent.duplicate,
            queued=turn.sent.queued,
            session=_session(turn.view),
        )

    @router.get(
        "/previews/{preview_id}/transcript",
        summary="An open test chat's whole conversation so far",
        response_model=TestChatTranscriptOut,
        responses=MISSING,
    )
    async def open_test_chat_transcript(
        preview_id: PreviewPath,
    ) -> TestChatTranscriptOut | Response:
        found = await previews.transcript(PreviewId(preview_id))
        if isinstance(found, Missing):
            return failure(found)
        return _transcript(found)

    @router.get(
        "/previews/{preview_id}/messages",
        summary="The conversation's messages after a cursor (after the world settled)",
        response_model=PreviewChatFeed,
        responses=MISSING,
    )
    async def read_messages(
        preview_id: PreviewPath, after: After = None
    ) -> PreviewChatFeed | Response:
        feed = await previews.messages(PreviewId(preview_id), after=after)
        return await _feed_or_failure(services, preview_id, feed)

    @router.post(
        "/previews/{preview_id}/events",
        summary="Make the mock send a signed event (a scenario `event:` entry)",
        response_model=PreviewChatFeed,
        responses=WRITE,
    )
    async def post_event(
        preview_id: PreviewPath, body: PreviewEventRequest
    ) -> PreviewChatFeed | Response:
        feed = await previews.post_event(
            PreviewId(preview_id),
            source=body.source,
            key=body.key,
            status=body.status,
            after=body.after,
        )
        return await _feed_or_failure(services, preview_id, feed)

    @router.post(
        "/previews/{preview_id}/clock",
        summary="Move the world's clock forward (due timers fire)",
        response_model=ClockOut,
        responses=WRITE,
    )
    async def advance_clock(preview_id: PreviewPath, body: ClockRequest) -> ClockOut | Response:
        try:
            by = parse_duration(body.advance)
        except ValueError as error:
            return _bad_request(str(error))
        moved = await previews.advance(PreviewId(preview_id), by=by, after=body.after)
        if isinstance(moved, Refused) and moved.code is RefusalCode.REFUSED:
            return _bad_request(moved.reason)
        if not isinstance(moved, ClockMoved):
            return failure(moved)
        view = await previews.get(PreviewId(preview_id))
        return ClockOut(
            clock_at=moved.clock_at,
            feed=_feed(moved.feed, view if isinstance(view, PreviewView) else None),
        )

    @router.get(
        "/previews/{preview_id}/traversals/{traversal_id}",
        summary="A traversal of the preview's world: visits, tool calls, decisions, model calls",
        response_model=TraversalReportOut,
        responses=MISSING,
    )
    async def traversal_report(
        preview_id: PreviewPath, traversal_id: UUID
    ) -> TraversalReportOut | Response:
        report = await previews.traversal(PreviewId(preview_id), TraversalId(traversal_id))
        if isinstance(report, Missing):
            return failure(report)
        view = await previews.get(PreviewId(preview_id))
        return _report(report, view.session if isinstance(view, PreviewView) else None)


async def _feed_or_failure(
    services: BuilderServices, preview_id: UUID, feed: Feed | Missing | Refused
) -> PreviewChatFeed | Response:
    if isinstance(feed, Missing | Refused):
        return failure(feed)
    view = await services.previews.get(PreviewId(preview_id))
    return _feed(feed, view if isinstance(view, PreviewView) else None)


def _request(body: PreviewCreateRequest) -> PreviewRequest:
    target = body.target
    return PreviewRequest(
        target=DraftTarget(graph_id=target.graph_id, revision=target.revision)
        if isinstance(target, DraftTargetIn)
        else VersionTarget(graph_id=target.graph_id, version=target.version),
        mode=body.mode,
        channel=body.channel,
        fixture=body.fixture,
        user_key=body.user_key,
        start_intent=body.start.intent if body.start is not None else None,
        inputs=dict(body.inputs),
        via=body.via.caller if body.via is not None else None,
    )


def _feed(feed: Feed, view: PreviewView | None) -> PreviewChatFeed:
    """The feed in the preview shape, with the failure the action caused."""
    session = view.session if view is not None else None
    ref_of = session.ref_of if session is not None else None
    return PreviewChatFeed(
        conversation_id=feed.conversation_id,
        cursor=feed.cursor,
        messages=[_message(entry, ref_of) for entry in feed.entries],
        failure=_failure(view.new_failure, session) if view is not None else None,
    )


def _message(entry: FeedEntry, ref_of: RefOf | None) -> PreviewChatMessage:
    """One feed entry as a preview message; a saved transcript uses the same shape."""
    message = chat_message(entry)
    meta = None
    if message.meta is not None:
        target_graph = message.meta.target_graph
        meta = PreviewMessageMeta(
            **message.meta.model_dump(exclude={"target_ref"}),
            target_ref=ref_of(target_graph) if ref_of and target_graph else None,
            node_id=_asking_node(message.choices),
        )
    return PreviewChatMessage(**message.model_dump(exclude={"meta"}), meta=meta)


def _summary(transcript: TestChatTranscript) -> TestChatSummaryOut:
    return TestChatSummaryOut(
        preview_id=transcript.preview_id,
        mode=transcript.mode,
        target_kind=transcript.target_kind,
        graph_id=transcript.graph_id,
        target_ref=transcript.target_ref,
        channel=transcript.channel,
        fixture=transcript.fixture,
        created_by=transcript.created_by,
        started_at=transcript.started_at,
        ended_at=transcript.ended_at,
        end_reason=transcript.end_reason,
        turns=transcript.turns,
        customer_messages=transcript.customer_messages,
    )


def _transcript(transcript: TestChatTranscript) -> TestChatTranscriptOut:
    items, unreadable = readable_entries(transcript.entries)
    if unreadable:
        # Counts only: a validation error's text quotes the entry (customer content).
        log.warning(
            "preview.transcript_entries_unreadable",
            preview_id=str(transcript.preview_id),
            unreadable=unreadable,
        )
    messages = []
    for item in items:
        shown_message = _message(item.entry, transcript.ref_of)
        messages.append(
            TranscriptMessage(
                **shown_message.model_dump(exclude={"meta"}),
                meta=shown_message.meta,
                conversation_id=item.conversation_id,
            )
        )
    return TestChatTranscriptOut(
        **_summary(transcript).model_dump(), messages=messages, unreadable_messages=unreadable
    )


def _uuid_cursor(token: str | None) -> Cursor | Response | None:
    if not token:
        return None
    try:
        return Cursor(str(UUID(token)))
    except ValueError:
        return _bad_request(f"cursor {token!r} is not a cursor this endpoint returned")


def _failure(
    found: PreviewFailure | None, session: PreviewSession | None
) -> PreviewFailureOut | None:
    if found is None:
        return None
    return PreviewFailureOut(
        node_id=found.node_id,
        reason_code=found.reason_code,
        message=found.message,
        graph=found.graph,
        target_ref=_target_ref(session, found.graph),
        node_type=found.node_type,
        traversal_id=found.traversal_id,
        detail=found.detail,
        at=found.at,
    )


def _target_ref(session: PreviewSession | None, graph: str) -> str | None:
    """`graph` (`id@version` in the world) as the builder names it: the target's
    `target_ref` (`id@draft:<revision>` for a draft), any other graph as itself."""
    if session is None:
        return None
    return session.target.target_ref if graph == session.target.installed_as else graph


def _event_source(
    name: str, statuses: tuple[str, ...], info: EventSourceInfo | None
) -> EventSourceOptionOut:
    """A mock event source, named and labelled from the catalog's source of that name."""
    labels = {s.value: s.label for s in info.statuses if s.label} if info is not None else {}
    return EventSourceOptionOut(
        name=name,
        statuses=list(statuses),
        title=info.title if info is not None else None,
        payload_type=info.payload_type if info is not None else None,
        status_labels={status: labels[status] for status in statuses if status in labels},
    )


def _bad_request(detail: str) -> Response:
    return problem(HTTPStatus.UNPROCESSABLE_ENTITY, detail, code=BAD_REQUEST)


def _asking_node(choices: list[Choice]) -> str | None:
    for choice in choices:
        payload = ButtonPayload.decode(choice.payload)
        if payload is not None:
            return payload.node_id
    return None


def _session(view: PreviewView) -> PreviewSessionOut:
    session, target = view.session, view.session.target
    return PreviewSessionOut(
        preview_id=session.preview_id,
        mode=session.mode,
        target=PreviewTargetOut(
            kind=target.kind.value,
            graph_id=target.graph_id,
            graph_kind=target.graph_kind.value,
            version=target.version,
            revision=target.revision,
            checksum=target.checksum or target.candidate_checksum,
            installed_as=target.installed_as,
            target_ref=target.target_ref,
            retired=target.retired,
        ),
        installed_as=target.installed_as,
        world=PreviewWorldOut(
            channel=session.channel,
            fixture=session.fixture,
            user_key=session.user_key,
            clock_at=view.clock_at,
            graphs=list(session.graphs),
            active=list(session.active),
            via=session.via,
            harness=session.harness,
        ),
        notes=list(session.notes),
        stale=view.stale,
        current_revision=view.current_revision,
        created_at=session.created_at,
        created_by=session.created_by,
        last_used_at=session.last_used_at,
        expires_at=view.expires_at,
        turns=session.turns,
        turns_left=view.turns_left,
        model_calls=view.model_calls,
        draft_errors=[DiagnosticOut.of(error) for error in view.draft_errors],
        failure=_failure(view.failure, session),
    )


def _report(report: TraversalReport, session: PreviewSession | None) -> TraversalReportOut:
    t = report.traversal
    failed = failed_visit(t, report.visits)
    frames = [FrameOut(graph=f"{f.graph_id}@{f.graph_version}", cursor=f.cursor) for f in t.frames]
    values = visit_values(report.visits, t)
    return TraversalReportOut(
        traversal=TraversalOut(
            id=t.id,
            graph=f"{t.graph_id}@{t.graph_version}",
            status=t.status.value,
            cursor=t.frames[-1].cursor if t.frames else "",
            frames=frames,
            outcome=t.outcome,
            failure=_failure(explain(failed), session) if failed is not None else None,
        ),
        visits=[
            VisitOut(
                seq=v.visit_seq,
                depth=v.frame_depth,
                graph=f"{v.graph_id}@{v.graph_version}",
                node_id=v.node_id,
                node_title=report.title_of(v),
                node_type=v.node_type,
                status=v.status.value,
                edge_label=v.edge_label,
                to_node_id=v.to_node_id,
                started_at=v.started_at,
                ended_at=v.ended_at,
                reason=_visit_reason(v.result.get("reason")),
                input=values[v.visit_seq].input,
                output=values[v.visit_seq].output,
                writes=values[v.visit_seq].writes,
                audit=values[v.visit_seq].audit,
                messages_sent=values[v.visit_seq].messages_sent,
            )
            for v in report.visits
        ],
        tool_calls=[
            ToolCallOut(
                tool=c.operation,
                node_id=c.node_id,
                visit_seq=c.visit_seq,
                op_class=c.op_class.value,
                status=c.status.value,
                outcome=c.error_category or c.business_reason,
                at=c.started_at,
                latency_ms=c.latency_ms,
                request=shown(c.request),
                response=shown(c.response),
            )
            for c in report.tool_calls
        ],
        decisions=[
            DecisionOut(
                node_id=d.node_id,
                visit_seq=d.visit_seq,
                policy_id=d.policy_id,
                matched_rule=d.matched_rule,
                is_unknown=d.is_unknown,
                inputs=shown_mapping(d.inputs),
                outcome=dict(d.outcome),
                decided_at=d.decided_at,
            )
            for d in report.decisions
        ],
        model_calls=[
            ModelCallOut(
                visit_seq=m.visit_seq,
                tier=m.tier,
                model=m.model,
                purpose=m.purpose.value,
                latency_ms=m.latency_ms,
                stop_reason=m.stop_reason,
                at=m.created_at,
            )
            for m in report.model_calls
        ],
    )


def _visit_reason(reason: object) -> str | None:
    return reason if isinstance(reason, str) and reason else None
