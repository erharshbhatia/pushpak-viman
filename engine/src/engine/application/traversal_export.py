"""Send every traversal that changed to the one connector that wants them, on a schedule, and with
them the messages the assistant couldn't handle and the mood signals messages showed.

`rengine worker` runs it as a task of its own, so an export never holds up timers or wakes. A due
export sends page after page and is due again an interval after its last one. Traversals are read
in the order they last changed, up to `SETTLE` ago: a checkpoint is stamped when its visit starts
and commits when the visit ends, so a newer one could still appear behind the cursor.
"""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from engine.application.traversal_activity import active_until
from engine.channels.kafka.delivery import customer_language, inbound_meta
from engine.conversation.plan import CannotHelp, Clarify, Menu, MenuLead
from engine.conversation.understanding import parse_understanding
from engine.conversation.wake_context import turn_session_id
from engine.domain.clock import Clock
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.errors import EngineError
from engine.domain.language import supported_language
from engine.domain.sentiment import SentimentRecord
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import Traversal, TraversalStatus
from engine.domain.traversal_export import (
    ExportedLookup,
    ExportedMood,
    ExportedNode,
    ExportedTraversal,
    ExportedUnhandledTurn,
    TraversalExportCursor,
    TraversalExportHook,
    TraversalExportPage,
    UnhandledReason,
)
from engine.domain.visit import NodeVisit
from engine.graph.compiled import GraphRef
from engine.graph.spec.nodes.base import SKIP, NodeSpecBase
from engine.graph.spec.nodes.registry import node_spec_class
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.graphs import GraphSource
from engine.runtime.walker import UNKNOWN_LABEL

log = get_logger(__name__)

SETTLE = timedelta(minutes=10)
"""Longer than the longest visit: a tool call with its retries, then the messages' phrasing."""
VISITS_PER_READ = 200
CALLS_PER_READ = 200
TURNS_FOR_LANGUAGE = 20
TURNS_PER_TRAVERSAL = 5
"""A page reads this many times more inbound turns than traversals; few of them are sent."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportSchedule:
    interval: timedelta
    retry_after: timedelta
    timeout: timedelta
    """Longest one hook call may run before the page counts as not taken."""
    page_size: int


class TraversalExporter:
    def __init__(
        self,
        hook: TraversalExportHook,
        *,
        uow_factory: UnitOfWorkFactory,
        graphs: GraphSource,
        clock: Clock,
        tenant_id: str,
        schedule: ExportSchedule,
    ) -> None:
        self._hook = hook
        self._uow_factory = uow_factory
        self._graphs = graphs
        self._clock = clock
        self._tenant_id = tenant_id
        self._schedule = schedule
        self._size = schedule.page_size

    async def run(self, *, poll_interval_s: float, stop: asyncio.Event) -> None:
        """Send what is due until `stop` is set; a fault is logged and tried again."""
        while not stop.is_set():
            sent = 0
            try:
                sent = await self.send_due()
            except Exception as error:
                log.error("traversal_export.pass_failed", error=type(error).__name__)
            if sent == 0:
                with suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=poll_interval_s)

    async def send_due(self) -> int:
        """Send the next page if one is due; returns how many records the hook took."""
        now = self._clock.now()
        # Room to read the page and call the hook; a worker that stops leaves it to the next one.
        lease = now + self._schedule.timeout * 4
        async with self._uow_factory() as uow:
            cursor = await uow.traversal_exports.claim(self._tenant_id, now=now, lease_until=lease)
            await uow.commit()
        if cursor is None:
            return 0
        try:
            page, position = await self._read(cursor, until=now - SETTLE)
            async with asyncio.timeout(self._schedule.timeout.total_seconds()):
                await self._hook(page)
        except Exception as error:
            # A page too big to take in time gets through once it is small enough.
            self._size = max(1, self._size // 2)
            log.warning(
                "traversal_export.failed",
                error=type(error).__name__,
                reason=str(error) if isinstance(error, EngineError) else None,
                after=cursor.sent_until.isoformat() if cursor.sent_until is not None else None,
                next_page_size=self._size,
            )
            retry_at = self._clock.now() + self._schedule.retry_after
            await self._save(replace(cursor, next_run_at=retry_at), lease)
            return 0
        is_last = page.complete_until is not None
        sent = replace(
            position, next_run_at=now + self._schedule.interval if is_last else self._clock.now()
        )
        if not await self._save(sent, lease):
            return 0
        if is_last:
            self._size = self._schedule.page_size
        log.info(
            "traversal_export.sent",
            traversals=len(page.traversals),
            unhandled=len(page.unhandled),
            moods=len(page.moods),
            is_last=is_last,
        )
        return len(page.traversals) + len(page.unhandled) + len(page.moods)

    async def _save(self, cursor: TraversalExportCursor, lease: datetime) -> bool:
        try:
            async with self._uow_factory() as uow:
                await uow.traversal_exports.save(cursor, lease=lease)
                await uow.commit()
        except LeaseLost:
            # Another worker sends the same page again; the receiver replaces what it has.
            log.warning("traversal_export.lease_lost")
            return False
        return True

    async def _read(
        self, cursor: TraversalExportCursor, *, until: datetime
    ) -> tuple[TraversalExportPage, TraversalExportCursor]:
        """The next page, and the cursor moved past it."""
        size = self._size
        turns_size = size * TURNS_PER_TRAVERSAL
        after = (
            (cursor.sent_until, cursor.sent_id)
            if cursor.sent_until is not None and cursor.sent_id is not None
            else None
        )
        after_turn = (
            (cursor.turns_sent_until, cursor.turns_sent_id)
            if cursor.turns_sent_until is not None and cursor.turns_sent_id is not None
            else None
        )
        async with self._uow_factory() as uow:
            changed = await uow.traversals.list_updated(
                self._tenant_id, after=after, until=until, limit=size
            )
            exported = [await self._export(uow, traversal) for traversal in changed]
            turns = await uow.turns.list_processed(
                self._tenant_id, after=after_turn, until=until, limit=turns_size
            )
        is_last = len(changed) < size and len(turns) < turns_size
        page = TraversalExportPage(
            traversals=tuple(exported),
            unhandled=tuple(sent for turn in turns if (sent := _unhandled(turn)) is not None),
            moods=tuple(mood for turn in turns if (mood := exported_mood(turn)) is not None),
            complete_until=until if is_last else None,
        )
        if changed:
            cursor = replace(cursor, sent_until=changed[-1].updated_at, sent_id=changed[-1].id)
        if turns:
            cursor = replace(
                cursor, turns_sent_until=turns[-1].processed_at, turns_sent_id=turns[-1].turn_id
            )
        return page, cursor

    async def _export(self, uow: UnitOfWork, traversal: Traversal) -> ExportedTraversal:
        visits = await _all_visits(uow, traversal)
        steps = [(visit, spec) for visit in visits if (spec := _step_spec(visit)) is not None]
        nodes: dict[str, ExportedNode] = {}
        for visit, _ in steps:
            key = _key(visit, traversal)
            nodes.setdefault(key, ExportedNode(key=key, title=self._node_title(visit)))
        root = self._graphs.get(GraphRef(traversal.graph_id, traversal.graph_version))
        origin = traversal.origin_conversation_id
        conversation = (
            await uow.conversations.get(ConversationId(origin)) if origin is not None else None
        )
        opening = (
            await uow.turns.last_inbound(conversation.conversation_id, until=traversal.created_at)
            if conversation is not None
            else None
        )
        return ExportedTraversal(
            traversal_id=traversal.id,
            graph_id=traversal.graph_id,
            graph_version=traversal.graph_version,
            graph_title=root.spec.graph.title if root is not None else None,
            status=traversal.status,
            outcome=traversal.outcome if traversal.status is TraversalStatus.COMPLETED else None,
            handed_off=any(spec.HANDS_OFF for _, spec in steps),
            started_at=traversal.created_at,
            updated_at=traversal.updated_at,
            ended_at=traversal.completed_at,
            active_until=active_until(visits),
            reply_due_at=await _reply_due_at(uow, traversal),
            turn_session_id=turn_session_id(opening, conversation.conversation_id)
            if conversation is not None
            else None,
            channel=conversation.channel if conversation is not None else None,
            language=await _chat_language(uow, opening) if opening is not None else None,
            nodes=tuple(nodes.values()),
            last_node_key=_key(steps[-1][0], traversal) if steps else None,
            lookups=tuple(
                ExportedLookup(
                    operation=call.operation,
                    error_category=call.error_category,
                    latency_ms=call.latency_ms,
                )
                for call in await _all_calls(uow, traversal)
                if call.op_class is ToolOpClass.READ and call.status is not ToolCallStatus.PENDING
            ),
        )

    def _node_title(self, visit: NodeVisit) -> str:
        """The author's title, else the id in words (`ask_amount` → "Ask amount")."""
        graph = self._graphs.get(GraphRef(visit.graph_id, visit.graph_version))
        node = graph.nodes.get(visit.node_id) if graph is not None else None
        title = node.spec.title if node is not None else None
        return title or visit.node_id.replace("_", " ").capitalize()


def _step_spec(visit: NodeVisit) -> type[NodeSpecBase] | None:
    """The visit's node type when it is worth telling: branches, lookups and messages are how a
    graph works, not a place a customer reaches or leaves from."""
    spec = node_spec_class(visit.node_type)
    if spec is None or not (spec.ASKS_QUESTION or spec.IS_WAIT or spec.IS_WRITE):
        return None
    # A guard that isn't true leaves the node without running it.
    if visit.edge_label == SKIP or (visit.edge_label == UNKNOWN_LABEL and not spec.IS_WRITE):
        return None
    return spec


def _key(visit: NodeVisit, traversal: Traversal) -> str:
    if visit.graph_id == traversal.graph_id:
        return visit.node_id
    return f"{visit.graph_id}.{visit.node_id}"


async def _all_visits(uow: UnitOfWork, traversal: Traversal) -> list[NodeVisit]:
    visits: list[NodeVisit] = []
    after: Cursor | None = None
    while True:
        page = await uow.node_visits.list_for_traversal(
            traversal.id, limit=VISITS_PER_READ, after=after
        )
        visits.extend(page.items)
        after = page.next_cursor
        if after is None:
            return visits


async def _all_calls(uow: UnitOfWork, traversal: Traversal) -> list[ToolCallRecord]:
    calls: list[ToolCallRecord] = []
    after: Cursor | None = None
    while True:
        page = await uow.tool_calls.list_for_traversal(
            traversal.id, limit=CALLS_PER_READ, after=after
        )
        calls.extend(page.items)
        after = page.next_cursor
        if after is None:
            return calls


def _unhandled(turn: TurnRecord) -> ExportedUnhandledTurn | None:
    reason = _unhandled_reason(turn)
    if reason is None:
        return None
    return ExportedUnhandledTurn(
        turn_session_id=turn_session_id(turn, turn.conversation_id),
        channel=turn.channel,
        received_at=turn.created_at,
        reason=reason,
    )


def _unhandled_reason(turn: TurnRecord) -> UnhandledReason | None:
    """Why the message got no help. Asking a workflow's question again is not such a case: the
    customer is being served."""
    understanding = parse_understanding(turn.understanding)
    if understanding is None:
        return None
    if understanding.failure is not None or understanding.rule == "model_down":
        return UnhandledReason.FAILED
    match understanding.plan.action if understanding.plan is not None else None:
        case CannotHelp():
            return UnhandledReason.CANNOT_HELP
        case Clarify() | Menu(lead=MenuLead.UNCLEAR | MenuLead.UNCLEAR_AGAIN):
            return UnhandledReason.NOT_UNDERSTOOD
        case _:
            return None


def exported_mood(turn: TurnRecord) -> ExportedMood | None:
    """The accepted mood signals of an inbound turn; None when it showed none."""
    record = SentimentRecord.of(turn.understanding)
    if record is None:
        return None
    return ExportedMood(
        turn_session_id=turn_session_id(turn, turn.conversation_id),
        channel=turn.channel,
        received_at=turn.created_at,
        signals=tuple(found.signal for found in record.signals),
    )


async def _chat_language(uow: UnitOfWork, opening: TurnRecord) -> str | None:
    """The language of the turn that started the traversal; a button says nothing about it, so
    then of the chat's latest turn that does."""
    recent = await uow.turns.recent(opening.conversation_id, limit=TURNS_FOR_LANGUAGE)
    inbound = [turn for turn in recent if turn.direction is TurnDirection.IN]
    inbound.sort(key=lambda turn: turn.created_at, reverse=True)
    return next((said for turn in (opening, *inbound) if (said := _turn_language(turn))), None)


def _turn_language(turn: TurnRecord) -> str | None:
    """What the platform says the caller speaks, else what the customer wrote in."""
    meta = inbound_meta(turn)
    spoken = meta.get("effectiveLanguage") if meta is not None else None
    said = spoken if isinstance(spoken, str) else customer_language(turn)
    return supported_language(said) if said is not None else None


async def _reply_due_at(uow: UnitOfWork, traversal: Traversal) -> datetime | None:
    prompt = traversal.prompt
    if (
        traversal.status is not TraversalStatus.AWAITING_INPUT
        or prompt is None
        or prompt.timer_id is None
    ):
        return None
    timer = await uow.timers.get(prompt.timer_id)
    return timer.due_at if timer is not None else None
