"""One wake of a traversal under its lease: visit, checkpoint, repeat until a pause or a sink.

Every visit is committed in its own unit of work (checkpoint per visit), and so are the
messages it produced: each is keyed `traversal_id:visit_seq:index` and handed to the listener
in that unit of work, so a message is sent iff its visit committed and a recovery
wake never has to re-send what an earlier wake committed. The final checkpoint
of a wake, in the same unit of work, also saves the `turn_result` of the turn being consumed,
tells the `OutcomeListener`, and releases the lease. Before finishing at a pause the mailbox is
read again inside that unit of work, so a signal that arrived during the wake is not left
waiting for the next poll.

A turn or start wake's `LLM_PHRASED` messages are model-phrased between the visit and its
checkpoint (never inside a transaction, the lease kept alive meanwhile); a phrasing that fails
or times out sends the fallback. Background wakes send fallbacks.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from engine.domain.clock import Clock
from engine.domain.outcome import RenderedMessage, TraversalOutcome, TurnResult
from engine.domain.placement import offered_ref, without_offered
from engine.domain.signal import StoredSignal
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.domain.visit import NodeVisit
from engine.expr.unknown import Unknown
from engine.graph.compiled import GraphRef
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.checkpoints import Checkpoint
from engine.runtime.durable.checkpoint_writer import write_checkpoint
from engine.runtime.durable.lease import LeaseKeeper
from engine.runtime.graphs import GraphRefresher
from engine.runtime.jumps import Landing
from engine.runtime.pauses import expiry_signal, stale_timer_signals, wait_signal
from engine.runtime.port import (
    ConversationContext,
    ConversationView,
    GraphsNotLoaded,
    MessagePhraser,
    MessagesEvent,
    OutcomeEvent,
    OutcomeListener,
    WakeTrigger,
)
from engine.runtime.services import WakeContext
from engine.runtime.walker import Walker

log = get_logger(__name__)

VISIT_BUDGET_EXCEEDED = "VISIT_BUDGET_EXCEEDED"
WAKE_FAILED_REPEATEDLY = "WAKE_FAILED_REPEATEDLY"
WAKE_FAILED_RESPONSE = "engine.wake_failed"
PHRASED_TRIGGERS = frozenset({WakeTrigger.TURN, WakeTrigger.START})
"""Wakes a customer is waiting on; background wakes send fallbacks."""


@dataclass(frozen=True, slots=True, kw_only=True)
class WakeSettings:
    lease_ttl: timedelta
    visit_budget: int
    wake_failed_message: str
    """The apology a customer gets when the traversal fails after repeated failed wakes."""
    phrasing_timeout: timedelta = timedelta(seconds=20)
    """Longest the wake waits for the phraser on one message before sending the fallback."""
    mailbox_limit: int = 1000
    """Pending signals read per pause (stale timer signals are retired as they are read)."""


class WakeWatch(Protocol):
    """Told what one wake does, as it does it (the worker's wake span, `wake_trace`). Every
    call is cheap, never raises, and changes nothing about the wake."""

    def conversation(self, view: ConversationView) -> None:
        """The conversation the wake runs for was loaded."""
        ...

    def offered(self, mailbox: Sequence[StoredSignal]) -> None:
        """These pending signals were read for the pause."""
        ...

    def working(self) -> None:
        """The wake has work: called before a visit, and after any other checkpoint."""
        ...

    def consumed(self, signal_ids: Sequence[UUID]) -> None:
        """A checkpoint consumed these signals."""
        ...


class _NoWatch:
    def conversation(self, view: ConversationView) -> None:
        return None

    def offered(self, mailbox: Sequence[StoredSignal]) -> None:
        return None

    def working(self) -> None:
        return None

    def consumed(self, signal_ids: Sequence[UUID]) -> None:
        return None


_NO_WATCH: WakeWatch = _NoWatch()


class WakeLoop:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        walker: Walker,
        keeper: LeaseKeeper,
        listener: OutcomeListener,
        clock: Clock,
        settings: WakeSettings,
        conversation: ConversationContext | None = None,
        refresher: GraphRefresher | None = None,
        phraser: MessagePhraser | None = None,
    ) -> None:
        """`refresher` reloads this process's graphs from the database when a traversal
        needs a version it has not loaded yet; without one a miss is not retried."""
        self._uow_factory = uow_factory
        self._walker = walker
        self._keeper = keeper
        self._listener = listener
        self._clock = clock
        self._settings = settings
        self._conversation = conversation
        self._refresher = refresher
        self._phraser = phraser

    async def run(
        self,
        traversal: Traversal,
        wake: WakeContext,
        *,
        answer: Turn | None = None,
        detour: bool = False,
        human: bool = False,
        jump: Landing | None = None,
        watch: WakeWatch | None = None,
    ) -> tuple[Traversal, TraversalOutcome]:
        """Walk a leased traversal until it pauses or ends; returns the state and outcome.

        `answer` is offered to the pending question; `detour` makes a waiting traversal
        follow its wait node's `turn` edge; `human` moves a paused traversal to its root
        graph's `defaults.on_human_request` node (the turn is consumed by that move); `jump`
        moves a traversal awaiting input back to a menu it asked (the turn is
        consumed). The lease is released at the end. `watch` is told what the wake does
        (tracing only).

        Raises `GraphsNotLoaded` before any visit if a graph version of the traversal's frames
        is still not loaded after one refresh."""
        watch = watch if watch is not None else _NO_WATCH
        await self._ensure_graphs(traversal)
        wake = await self._with_conversation(traversal, wake, watch)
        messages: list[RenderedMessage] = []
        visits = 0
        while True:
            checkpoint = await self._next_checkpoint(
                traversal,
                wake,
                answer=answer,
                detour=detour,
                human=human,
                jump=jump,
                watch=watch,
            )
            if checkpoint is None:
                outcome = self._with_messages(self._walker.paused_outcome(traversal), messages)
                traversal = await self._finish(traversal, outcome, wake, changed=visits > 0)
                return traversal, outcome
            watch.working()
            watch.consumed(checkpoint.effects.consume)
            if checkpoint.consumed_answer:
                updated = checkpoint.traversal
                if not detour and wake.turn is not None:
                    updated = replace(updated, last_input_turn_id=wake.turn.id)
                answer, detour, human, jump = None, False, False, None
                checkpoint = replace(checkpoint, traversal=replace(updated, active_turn=wake.turn))
            visits += 1
            if visits > self._settings.visit_budget:
                log.error("walk.visit_budget_exceeded", traversal_id=str(traversal.id))
                checkpoint = self._walker.fail(traversal, VISIT_BUDGET_EXCEEDED)
            checkpoint = _keyed(checkpoint, traversal)
            checkpoint = await self._phrased(checkpoint, traversal, wake)
            messages.extend(checkpoint.messages)
            traversal, ended = await self._checkpoint(traversal, checkpoint, wake, messages)
            if ended is not None:
                return traversal, ended
            visit = checkpoint.visit
            if visit is not None and (ref := offered_ref(visit.result)) is not None:
                wake = replace(wake, placed=without_offered(wake.placed, (ref,)))

    async def fail_repeatedly(
        self, traversal_id: TraversalId, owner: str, wake: WakeContext
    ) -> tuple[Traversal, TraversalOutcome] | None:
        """End a traversal whose wakes keep raising: the lease `owner` still holds
        is used to checkpoint a `FAILED` end whose outcome carries a plain apology (no model
        call, no hand-off) and goes through the listener like any other end. Returns None if
        the traversal is gone, ended, or no longer `owner`'s."""
        async with self._uow_factory() as uow:
            current = await uow.traversals.get(traversal_id)
        if current is None or current.status.is_terminal or current.lease_owner != owner:
            return None
        apology = RenderedMessage(
            response_id=WAKE_FAILED_RESPONSE, text=self._settings.wake_failed_message
        )
        checkpoint = _keyed(
            replace(self._walker.fail(current, WAKE_FAILED_REPEATEDLY), messages=(apology,)),
            current,
        )
        saved, outcome = await self._checkpoint(current, checkpoint, wake, checkpoint.messages)
        if outcome is None:  # a failed end never defers to a pending signal
            raise AssertionError("a failed traversal checkpoint must end the wake")
        return saved, outcome

    # --- visits ----------------------------------------------------------------------------

    async def _next_checkpoint(
        self,
        traversal: Traversal,
        wake: WakeContext,
        *,
        answer: Turn | None,
        detour: bool,
        human: bool = False,
        jump: Landing | None = None,
        watch: WakeWatch = _NO_WATCH,
    ) -> Checkpoint | None:
        status = traversal.status
        if status.is_terminal:
            return None

        if human and status not in (TraversalStatus.RUNNING, TraversalStatus.WAITING_HUMAN):
            # The request leaves the question (or wait) for the root graph's
            # human-request node; the turn is consumed by this move.
            return replace(self._walker.request_human(traversal), consumed_answer=True)
        if status is TraversalStatus.RUNNING:
            mailbox = await self._mailbox(traversal) if self._at_wait(traversal) else ()
            watch.offered(mailbox)
            watch.working()
            async with self._keeper.held(traversal.id, _owner(traversal)):
                return await self._walker.visit(traversal, wake=wake, mailbox=mailbox)
        mailbox = await self._mailbox(traversal)
        watch.offered(mailbox)
        if status is TraversalStatus.AWAITING_INPUT:
            expired = expiry_signal(traversal, mailbox)
            if expired is not None or self._past_deadline(traversal):
                # An expired question never takes an answer; a turn that arrives
                # late is answered by the expiry path (it counts as consumed).
                checkpoint = self._walker.expire(traversal, expired, wake)
                return replace(checkpoint, consumed_answer=answer is not None or jump is not None)
            if jump is not None:
                # Only a run asking a question is moved (never a wait or a
                # person); an expired question expires first.
                return replace(self._walker.jump(traversal, jump), consumed_answer=True)
            if answer is None:
                return None
            watch.working()
            async with self._keeper.held(traversal.id, _owner(traversal)):
                return await self._walker.visit(
                    traversal, wake=wake, mailbox=mailbox, answer=answer
                )
        if detour:
            return self._walker.follow_turn(traversal, wake)
        signal = wait_signal(traversal, mailbox)
        if signal is None:
            return None
        watch.working()
        async with self._keeper.held(traversal.id, _owner(traversal)):
            return await self._walker.visit(traversal, wake=wake, mailbox=(signal,))

    async def _phrased(
        self, checkpoint: Checkpoint, traversal: Traversal, wake: WakeContext
    ) -> Checkpoint:
        """The checkpoint with its `LLM_PHRASED` messages model-phrased (turn and start wakes
        only). Runs before the checkpoint's transaction opens; any failure keeps the fallback."""
        if self._phraser is None or wake.trigger not in PHRASED_TRIGGERS:
            return checkpoint
        if not any(m.mode == "LLM_PHRASED" for m in checkpoint.messages):
            return checkpoint
        phrased: list[RenderedMessage] = []
        async with self._keeper.held(traversal.id, _owner(traversal)):
            for message in checkpoint.messages:
                phrased.append(await self._phrase(traversal.id, message, wake))
        return replace(checkpoint, messages=tuple(phrased))

    async def _phrase(
        self, traversal_id: TraversalId, message: RenderedMessage, wake: WakeContext
    ) -> RenderedMessage:
        if message.mode != "LLM_PHRASED" or self._phraser is None:
            return message
        turn_id = wake.turn.id if wake.turn is not None else None
        try:
            async with asyncio.timeout(self._settings.phrasing_timeout.total_seconds()):
                text = await self._phraser.phrase(traversal_id, message, turn_id)
        except Exception:
            log.warning("phrasing.fallback", traversal_id=str(traversal_id), exc_info=True)
            return message
        return message.model_copy(update={"text": text}) if text.strip() else message

    async def _checkpoint(
        self,
        traversal: Traversal,
        checkpoint: Checkpoint,
        wake: WakeContext,
        messages: Sequence[RenderedMessage],
    ) -> tuple[Traversal, TraversalOutcome | None]:
        """Commit one checkpoint; if it pauses or ends the wake (and no signal is already waiting
        for the new pause), finish the wake in the same unit of work."""
        now = self._clock.now()
        async with self._uow_factory() as uow:
            outcome = None
            state = checkpoint.traversal
            if checkpoint.stop is not None and not await self._has_signal_for(uow, state):
                outcome = self._with_messages(checkpoint.stop, messages)
                state = await self._save_turn_result(uow, state, outcome, wake)
            saved = await write_checkpoint(
                uow,
                replace(checkpoint, traversal=state),
                owner=_owner(traversal),
                expected_version=traversal.version,
                lease_until=now + self._settings.lease_ttl,
                now=now,
            )
            if checkpoint.messages:
                await self._listener.on_messages(uow, self._messages_event(saved, checkpoint, wake))
            if outcome is not None:
                await self._listener.on_outcome(uow, self._event(saved, outcome, wake))
                saved = await uow.traversals.release_lease(
                    saved.id, owner=_owner(traversal), expected_version=saved.version
                )
            await uow.commit()
        visit = checkpoint.visit
        log.info(
            "visit.checkpointed",
            **_placed_fields(visit),
            traversal_id=str(saved.id),
            visit_seq=saved.last_visit_seq,
            graph_id=visit.graph_id if visit is not None else None,
            graph_version=visit.graph_version if visit is not None else None,
            node_id=visit.node_id if visit is not None else None,
            node_title=self._node_title(visit),
            edge_label=visit.edge_label if visit is not None else None,
            status=saved.status.value,
        )
        return saved, outcome

    async def _finish(
        self, traversal: Traversal, outcome: TraversalOutcome, wake: WakeContext, *, changed: bool
    ) -> Traversal:
        """End a wake that has nothing (more) to do: save the turn's outcome, release."""
        async with self._uow_factory() as uow:
            state = await self._save_turn_result(uow, traversal, outcome, wake)
            if state is not traversal:
                now = self._clock.now()
                traversal = await uow.traversals.save_checkpoint(
                    state,
                    expected_version=traversal.version,
                    owner=_owner(traversal),
                    lease_until=now + self._settings.lease_ttl,
                )
            if changed:
                await self._listener.on_outcome(uow, self._event(traversal, outcome, wake))
            traversal = await uow.traversals.release_lease(
                traversal.id, owner=_owner(traversal), expected_version=traversal.version
            )
            await uow.commit()
        return traversal

    # --- helpers ---------------------------------------------------------------------------

    def _node_title(self, visit: NodeVisit | None) -> str | None:
        if visit is None:
            return None
        return self._walker.node_title(GraphRef(visit.graph_id, visit.graph_version), visit.node_id)

    async def _ensure_graphs(self, traversal: Traversal) -> None:
        """Read-through for a process that has not reloaded yet: if the traversal's
        graph versions, or the subgraphs they reach, are not loaded, refresh once. A frame
        version still missing ends the wake before any visit with `GraphsNotLoaded`: a paused
        traversal's lease is released so the next turn or signal retries; a running one keeps
        its lease, which expires into the recovery sweep. A subgraph still missing is left to
        the walker, which fails the traversal only if it really enters it."""
        if traversal.status.is_terminal:
            return  # nothing will be visited
        missing = self._walker.missing_graphs(traversal)
        if not missing:
            return
        log.warning(
            "graph.require.miss",
            traversal_id=str(traversal.id),
            missing=missing.refs(),
            refreshing=self._refresher is not None,
        )
        if self._refresher is not None:
            await self._refresher.refresh()
            missing = self._walker.missing_graphs(traversal)
        if not missing.frames:
            return
        if traversal.status is TraversalStatus.AWAITING_INPUT or traversal.status.is_waiting:
            async with self._uow_factory() as uow:
                await uow.traversals.release_lease(
                    traversal.id, owner=_owner(traversal), expected_version=traversal.version
                )
                await uow.commit()
        raise GraphsNotLoaded(
            f"traversal {traversal.id} needs {[str(ref) for ref in missing.frames]}, which this "
            "process has not loaded; retry shortly"
        )

    async def _save_turn_result(
        self, uow: UnitOfWork, traversal: Traversal, outcome: TraversalOutcome, wake: WakeContext
    ) -> Traversal:
        """Save the outcome for the turn being consumed (or the turn that woke a traversal
        without being consumed) and clear `active_turn`."""
        turn = traversal.active_turn or (wake.turn if wake.trigger is WakeTrigger.TURN else None)
        if turn is None:
            return traversal
        await uow.turn_results.put(
            TurnResult(
                traversal_id=traversal.id,
                turn_id=turn.id,
                tenant_id=traversal.tenant_id,
                outcome=outcome,
                recorded_at=self._clock.now(),
            )
        )
        return replace(traversal, active_turn=None) if traversal.active_turn else traversal

    async def _has_signal_for(self, uow: UnitOfWork, traversal: Traversal) -> bool:
        if traversal.status.is_terminal:
            return False
        pending = await uow.signals.list_pending(traversal.id, limit=self._settings.mailbox_limit)
        if traversal.status is TraversalStatus.AWAITING_INPUT:
            return expiry_signal(traversal, pending) is not None
        return wait_signal(traversal, pending) is not None

    async def _mailbox(self, traversal: Traversal) -> tuple[StoredSignal, ...]:
        """Pending signals, after retiring timer signals no pause can accept any more."""
        async with self._uow_factory() as uow:
            pending = await uow.signals.list_pending(
                traversal.id, limit=self._settings.mailbox_limit
            )
            stale = stale_timer_signals(traversal, pending)
            for signal in stale:
                await uow.signals.mark_consumed(
                    signal.signal_id,
                    visit_seq=max(traversal.last_visit_seq, 1),
                    now=self._clock.now(),
                )
            await uow.commit()
        return tuple(s for s in pending if s not in stale)

    def _past_deadline(self, traversal: Traversal) -> bool:
        prompt = traversal.prompt
        expires_at = prompt.question.expires_at if prompt is not None else None
        return expires_at is not None and self._clock.now() >= expires_at

    def _at_wait(self, traversal: Traversal) -> bool:
        frame = traversal.top
        graph = self._walker.graph(GraphRef(frame.graph_id, frame.graph_version))
        return graph.node(frame.cursor).spec.IS_WAIT

    def _event(
        self, traversal: Traversal, outcome: TraversalOutcome, wake: WakeContext
    ) -> OutcomeEvent:
        return OutcomeEvent(
            traversal_id=traversal.id,
            case_id=traversal.case_id,
            trigger=wake.trigger,
            outcome=outcome,
            turn_id=wake.turn.id if wake.turn is not None else None,
        )

    def _messages_event(
        self, traversal: Traversal, checkpoint: Checkpoint, wake: WakeContext
    ) -> MessagesEvent:
        return MessagesEvent(
            traversal_id=traversal.id,
            case_id=traversal.case_id,
            trigger=wake.trigger,
            messages=checkpoint.messages,
            turn_id=wake.turn.id if wake.turn is not None else None,
        )

    async def _with_conversation(
        self, traversal: Traversal, wake: WakeContext, watch: WakeWatch = _NO_WATCH
    ) -> WakeContext:
        """Bind the `conversation` variable for this wake, if a source is wired."""
        if self._conversation is None or not isinstance(wake.conversation, Unknown):
            return wake
        async with self._uow_factory() as uow:
            view = await self._conversation.load(uow, traversal, wake.turn)
        watch.conversation(view)
        return replace(
            wake,
            conversation=view.values,
            contact=view.contact,
            caller_address=view.caller_address,
            turn_session_id=view.turn_session_id,
            placed=view.placed,
        )

    @staticmethod
    def _with_messages(
        outcome: TraversalOutcome, messages: Sequence[RenderedMessage]
    ) -> TraversalOutcome:
        return outcome.model_copy(update={"messages": tuple(messages)})


def _keyed(checkpoint: Checkpoint, traversal: Traversal) -> Checkpoint:
    """Stamp the checkpoint's messages with their delivery keys: the visit's
    sequence number and the message's index. A checkpoint without a visit (a failed or expired
    end) is keyed on the last visit's number plus `end`, so it cannot collide with it."""
    if not checkpoint.messages:
        return checkpoint
    visit = checkpoint.visit
    base = (
        f"{traversal.id}:{visit.visit_seq}"
        if visit is not None
        else f"{traversal.id}:{traversal.last_visit_seq}:end"
    )
    return replace(
        checkpoint,
        messages=tuple(
            m.model_copy(update={"delivery_key": f"{base}:{index}"})
            for index, m in enumerate(checkpoint.messages)
        ),
    )


def _owner(traversal: Traversal) -> str:
    """The lease token this wake holds (unique per wake, so one process never walks a
    traversal twice at once)."""
    if traversal.lease_owner is None:
        raise ValueError(f"traversal {traversal.id} is walked without a lease")
    return traversal.lease_owner


def _placed_fields(visit: NodeVisit | None) -> dict[str, JsonValue]:
    """What a visit used from an earlier message (a placed answer skipping a
    question, or a value reading's value), from its audit: masked labels, never the value."""
    audit = visit.result.get("audit") if visit is not None else None
    if not isinstance(audit, dict):
        return {}
    fields: dict[str, JsonValue] = {}
    if isinstance(prefilled := audit.get("prefilled"), dict):
        fields["prefilled"] = prefilled
    if isinstance(placed := audit.get("placed_labels"), dict):
        fields["placed"] = placed
    return fields
