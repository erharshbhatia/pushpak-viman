"""The walker: visits the cursor node, runs its executor, and turns the result into the next
state of the traversal (a `Checkpoint`). One call = one visit; the runtime loops, commits
each checkpoint, and stops at a pause or a sink (`walk_until_yield`).

Pure with respect to storage: pending signals come in as `mailbox`, and every row to write
leaves as `Effects`. Node types are never switched on here; executors return results.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta

from engine.domain.clock import Clock
from engine.domain.conversation import ConversationId
from engine.domain.ids import IdGenerator
from engine.domain.outcome import Completed, TraversalOutcome
from engine.domain.signal import StoredSignal
from engine.domain.traversal import (
    Frame,
    OpenWait,
    PendingPrompt,
    SubgraphReturn,
    Traversal,
    TraversalStatus,
)
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.expr.functions import parse_duration
from engine.expr.port import ExpressionEvaluationError
from engine.expr.unknown import Unknown
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.registry import UnknownGraph
from engine.graph.spec.nodes.base import SKIP, TURN
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import Complete, Enter, Fail, Follow, NodeResult, Wait, WaitRequest, Yield
from engine.nodes.values import as_duration
from engine.observability.trace_ids import trace_scope
from engine.observability.tracing import NoOpTracer, SpanKind, SpanSpec, Tracer
from engine.runtime.checkpoints import Checkpoint
from engine.runtime.context import WalkerNodeContext
from engine.runtime.follow import follow_checkpoint, wait_checkpoint
from engine.runtime.graphs import GraphSource, MissingGraphs, missing_graphs
from engine.runtime.jumps import Landing
from engine.runtime.matching import matches_request, preferred_signal
from engine.runtime.pauses import (
    expire_to_root,
    human_request_to_root,
    jump_to_menu,
    paused_outcome,
)
from engine.runtime.services import NodeServices, WakeContext
from engine.runtime.visit_effects import (
    VisitFrame,
    ask_checkpoint,
    end_checkpoint,
    enter_checkpoint,
    return_checkpoint,
)

UNKNOWN_LABEL = "unknown"


def _visit_outcome(checkpoint: Checkpoint) -> dict[str, str | int | None]:
    visit = checkpoint.visit
    if visit is None:
        return {"status": checkpoint.traversal.status.value}
    return {"status": visit.status.value, "edge_label": visit.edge_label}


@dataclass(frozen=True, slots=True, kw_only=True)
class WalkerSettings:
    default_prompt_ttl: timedelta = timedelta(hours=24)


class Walker:
    def __init__(
        self,
        *,
        graphs: GraphSource,
        executors: ExecutorRegistry,
        services: NodeServices,
        clock: Clock,
        ids: IdGenerator,
        settings: WalkerSettings | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._graphs = graphs
        self._executors = executors
        self._services = services
        self._clock = clock
        self._ids = ids
        self._settings = settings or WalkerSettings()

    # --- what the runtime asks -----------------------------------------------------------

    async def visit(
        self,
        traversal: Traversal,
        *,
        wake: WakeContext,
        mailbox: Sequence[StoredSignal] = (),
        answer: Turn | None = None,
    ) -> Checkpoint:
        """Visit the cursor node. `answer` is offered only if this node's question is pending."""
        at = self._at(traversal)
        spec = SpanSpec(
            kind=SpanKind.VISIT,
            name=at.node.spec.title or at.node.id,
            metadata={
                "traversal_id": str(traversal.id),
                "node_id": at.node.id,
                "node_type": at.node.node_type,
                "visit_seq": at.visit_seq,
                "graph": f"{traversal.top.graph_id}@{traversal.top.graph_version}",
                "wake": wake.trigger.value,
            },
        )
        with (
            trace_scope(traversal_id=traversal.id, node_id=at.node.id, visit_seq=at.visit_seq),
            self._tracer.span(spec) as span,
        ):
            checkpoint = await self._visit(at, traversal, wake=wake, mailbox=mailbox, answer=answer)
            outcome = _visit_outcome(checkpoint)
            # A failed visit returns a checkpoint, it does not raise: flag the span here. The
            # visit's and the traversal's FAILED status share one value.
            failed = outcome["status"] == TraversalStatus.FAILED.value
            stop = checkpoint.stop
            span.update(
                metadata=outcome,
                error="VISIT_FAILED" if failed else None,
                error_detail=stop.reason if failed and isinstance(stop, Completed) else None,
            )
            return checkpoint

    async def _visit(
        self,
        at: VisitFrame,
        traversal: Traversal,
        *,
        wake: WakeContext,
        mailbox: Sequence[StoredSignal],
        answer: Turn | None,
    ) -> Checkpoint:
        prompt = traversal.prompt if _here(traversal.prompt, at) else None
        offered = answer if prompt is not None else None
        resumed = traversal.wait if _here(traversal.wait, at) else None
        walked_in = prompt is None and traversal.top.returned is None
        state = prompt.state if prompt is not None and offered is not None else None
        ctx = self._context(at, traversal.top, wake, answer=offered, prompt_state=state)
        try:
            result = await self._run(at, ctx, fresh=walked_in and resumed is None)
            rekeyed: OpenWait | None = None
            if (
                isinstance(result, Wait)
                and resumed is not None
                and not _resumes(resumed, result.request)
            ):
                # Walked back in for another key, so this is a new wait (fresh
                # deadline, its own matching); the old one closes as if superseded.
                rekeyed, resumed = resumed, None
                if walked_in and at.node.spec.guard is not None:
                    result = await self._run(at, ctx, fresh=True)
            if not isinstance(result, Wait):
                return self._settle(
                    at, result, wake, answered=offered is not None, superseded=rekeyed
                )
            superseded = traversal.wait if resumed is None else None
            signal = _first(mailbox, resumed, result.request)
            if signal is None:
                return wait_checkpoint(
                    at, result.request, resumed, superseded, self._ids, messages=result.messages
                )
            signalled = self._context(at, traversal.top, wake, signal=signal)
            accepted = await self._run(at, signalled, fresh=False)
            return self._settle(
                at,
                accepted,
                wake,
                resumed=resumed,
                signal=signal,
                new_wait=result.request if resumed is None else None,
                superseded=superseded,
            )
        except ExpressionEvaluationError as error:
            return self.fail(traversal, f"expression failed at node '{at.node.id}': {error}", at=at)

    def follow_turn(self, traversal: Traversal, wake: WakeContext) -> Checkpoint | None:
        """A customer turn while waiting: follow the wait node's `turn` edge, keeping the wait
        open. None if the node has no `turn` edge. The turn counts as consumed, so
        a crash during the detour never offers it again to a question."""
        at = self._at(traversal)
        if not _here(traversal.wait, at) or TURN not in at.node.edges:
            return None
        return self._follow(
            at, Follow(TURN, keeps_wait=True), wake, answered=True, resumed=traversal.wait
        )

    def expire(
        self, traversal: Traversal, signal: StoredSignal | None, wake: WakeContext
    ) -> Checkpoint:
        """The pending question expired: follow the node's `timeout` edge, or pop to the root
        graph's `defaults.on_prompt_expired` node. `signal` is its fired expiry
        timer, or None when the deadline passed before the timer was delivered."""
        at = self._at(traversal)
        if "timeout" in at.node.edges:
            return self._follow(at, Follow("timeout"), wake, signal=signal)
        return expire_to_root(at, signal, self._graph(traversal.frames[0]))

    def request_human(self, traversal: Traversal) -> Checkpoint:
        """The customer asked for a person: leave the pending question or wait
        for the root graph's `defaults.on_human_request` node."""
        return human_request_to_root(self._at(traversal), self._graph(traversal.frames[0]))

    def jump(self, traversal: Traversal, landing: Landing) -> Checkpoint:
        """Leave the pending question for a menu the run asked before
        (`runtime.jumps`)."""
        frame = traversal.frames[min(landing.depth, traversal.depth)]
        return jump_to_menu(
            self._at(traversal),
            landing.depth,
            self._graph(frame),
            landing.node_id,
            fresh=landing.fresh,
        )

    def fail(
        self, traversal: Traversal, reason: str, *, at: VisitFrame | None = None
    ) -> Checkpoint:
        return end_checkpoint(
            at, traversal, self._clock.now(), status=TraversalStatus.FAILED, reason=reason
        )

    def paused_outcome(self, traversal: Traversal) -> TraversalOutcome:
        """The outcome of a traversal that is paused or ended, without walking it."""
        return paused_outcome(traversal, self._graph)

    # --- one visit -------------------------------------------------------------------------

    async def _run(self, at: VisitFrame, ctx: WalkerNodeContext, *, fresh: bool) -> NodeResult:
        if fresh and at.node.spec.guard is not None:
            verdict = ctx.evaluate("guard")
            if isinstance(verdict, Unknown):
                return Follow(UNKNOWN_LABEL)
            if verdict is not True:
                return Follow(SKIP)
        executor = self._executors.get(at.node.spec)
        if executor is None:
            return Fail(f"no executor for node type {at.node.node_type}")
        return await executor.execute(at.node.spec, ctx)

    def _settle(
        self,
        at: VisitFrame,
        result: NodeResult,
        wake: WakeContext,
        *,
        answered: bool = False,
        resumed: OpenWait | None = None,
        signal: StoredSignal | None = None,
        new_wait: WaitRequest | None = None,
        superseded: OpenWait | None = None,
    ) -> Checkpoint:
        consumed = (signal,) if signal is not None else ()
        match result:
            case Follow():
                return self._follow(
                    at,
                    result,
                    wake,
                    answered=answered,
                    resumed=resumed,
                    signal=signal,
                    new_wait=new_wait,
                    superseded=superseded,
                )
            case Yield():
                ttl = self._prompt_ttl(at, wake)
                return ask_checkpoint(
                    at,
                    result.question,
                    attempt=result.attempt,
                    state=dict(result.state),
                    ttl=ttl,
                    ids=self._ids,
                    audit=result.audit,
                    writes=result.writes,
                )
            case Wait():
                reason = f"node '{at.node.id}' returned a wait for a matching signal"
                return end_checkpoint(
                    at,
                    at.traversal,
                    at.now,
                    status=TraversalStatus.FAILED,
                    reason=reason,
                    consume=consumed,
                )
            case Fail():
                return end_checkpoint(
                    at,
                    at.traversal,
                    at.now,
                    status=TraversalStatus.FAILED,
                    reason=result.reason,
                    consume=consumed,
                )
            case Enter():
                return self._enter(at, result)
            case Complete():
                return self._complete(at, result)

    def _follow(
        self,
        at: VisitFrame,
        result: Follow,
        wake: WakeContext,
        *,
        answered: bool = False,
        resumed: OpenWait | None = None,
        signal: StoredSignal | None = None,
        new_wait: WaitRequest | None = None,
        superseded: OpenWait | None = None,
    ) -> Checkpoint:
        return follow_checkpoint(
            at,
            result,
            ids=self._ids,
            context=lambda frame: self._context(at, frame, wake),
            answered=answered,
            resumed=resumed,
            signal=signal,
            new_wait=new_wait,
            superseded=superseded,
        )

    def _enter(self, at: VisitFrame, result: Enter) -> Checkpoint:
        try:
            subgraph = self._graphs.require(result.graph)
        except UnknownGraph as error:
            return end_checkpoint(
                at, at.traversal, at.now, status=TraversalStatus.FAILED, reason=str(error)
            )
        frame = Frame(
            graph_id=subgraph.id,
            graph_version=subgraph.version,
            cursor=subgraph.entry,
            inputs=dict(result.inputs),
        )
        return enter_checkpoint(at, subgraph, frame)

    def _complete(self, at: VisitFrame, result: Complete) -> Checkpoint:
        if at.depth == 0:
            return end_checkpoint(
                at,
                at.traversal,
                at.now,
                status=TraversalStatus.COMPLETED,
                outcome=result.outcome,
                chat_status=result.chat_status,
            )
        return return_checkpoint(at, SubgraphReturn(result.outcome, dict(result.output)))

    def graph(self, ref: GraphRef) -> CompiledGraph:
        return self._graphs.require(ref)

    def node_title(self, graph: GraphRef, node_id: str) -> str | None:
        """The node's display title for logs; None when untitled or not loaded."""
        compiled = self._graphs.get(graph)
        node = compiled.nodes.get(node_id) if compiled is not None else None
        return node.spec.title if node is not None else None

    def missing_graphs(self, traversal: Traversal) -> MissingGraphs:
        """Graph versions of the traversal's frames (and the subgraphs they reach) that the
        graph source has not loaded."""
        return missing_graphs(self._graphs, traversal.frames)

    # --- helpers ---------------------------------------------------------------------------

    def _at(self, traversal: Traversal) -> VisitFrame:
        graph = self._graph(traversal.top)
        now = self._clock.now()
        return VisitFrame(
            traversal=traversal,
            graph=graph,
            node=graph.node(traversal.top.cursor),
            visit_seq=traversal.last_visit_seq + 1,
            started_at=now,
            now=now,
        )

    def _graph(self, frame: Frame) -> CompiledGraph:
        return self._graphs.require(GraphRef(frame.graph_id, frame.graph_version))

    def _context(
        self,
        at: VisitFrame,
        frame: Frame,
        wake: WakeContext,
        *,
        answer: Turn | None = None,
        prompt_state: Mapping[str, JsonValue] | None = None,
        signal: StoredSignal | None = None,
    ) -> WalkerNodeContext:
        root_defaults = self._graph(at.traversal.frames[0]).spec.defaults
        defaults = at.graph.spec.defaults
        origin = at.traversal.origin_conversation_id
        return WalkerNodeContext(
            graph=at.graph,
            node=at.node,
            traversal_id=at.traversal.id,
            case_id=at.traversal.case_id,
            conversation_id=ConversationId(origin) if origin is not None else None,
            allow_prefetch_data=(root_defaults is None or root_defaults.allow_prefetch_data)
            and (defaults is None or defaults.allow_prefetch_data),
            frame=frame,
            frame_depth=at.depth,
            visit_seq=at.visit_seq,
            now=at.now,
            ids=self._ids,
            wake=wake,
            services=self._services,
            answer=answer,
            prompt_state=prompt_state,
            signal=signal,
            stack=at.traversal.frames,
        )

    def _prompt_ttl(self, at: VisitFrame, wake: WakeContext) -> timedelta:
        if "prompt_ttl" in at.node.exprs:
            ttl = as_duration(self._context(at, at.traversal.top, wake).evaluate("prompt_ttl"))
            if ttl is not None:
                return ttl
        defaults = self._graph(at.traversal.frames[0]).spec.defaults
        if defaults is not None and defaults.prompt_ttl is not None:
            return parse_duration(defaults.prompt_ttl)
        return self._settings.default_prompt_ttl


def _here(pause: OpenWait | PendingPrompt | None, at: VisitFrame) -> bool:
    return pause is not None and pause.node_id == at.node.id and pause.frame_depth == at.depth


def _resumes(wait: OpenWait, request: WaitRequest) -> bool:
    """Whether walking back into the wait's node resumes it: the freshly evaluated key is the
    open wait's key. Kind, source and hints come from the node's spec, so only the key, which
    is evaluated from context, can differ between two walks into the same node."""
    return wait.event_key == request.event_key


def _first(
    mailbox: Sequence[StoredSignal], resumed: OpenWait | None, request: WaitRequest
) -> StoredSignal | None:
    if resumed is not None:
        return preferred_signal(mailbox, resumed)
    return next((s for s in mailbox if matches_request(s, request)), None)
