"""`WalkerNodeContext`: the walker's implementation of `NodeContext` for one visit.

Freshness: a fact past its declared freshness (graph `context.<slot>.freshness`) reads as
`UNKNOWN` in expressions and templates; `REALTIME` facts only within the wake that observed
them (V010).
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from engine.domain.case import CaseId
from engine.domain.conversation import ConversationId
from engine.domain.facts import Fact, FactSource
from engine.domain.ids import IdGenerator
from engine.domain.outcome import RenderedMessage, StoredAttachment
from engine.domain.placement import PlacedAnswer
from engine.domain.signal import StoredSignal
from engine.domain.traversal import Frame, SubgraphReturn, TraversalId
from engine.domain.turn import Turn
from engine.domain.values import JsonValue
from engine.expr.port import Activation, CompiledExpr
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.analysis.message_values import message_value_key
from engine.graph.analysis.question_map import question_key
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.context import freshness_max_age, observation
from engine.graph.spec.nodes.fetch import FetchSpec
from engine.graph.spec.responses import ResponseMode
from engine.nodes.ports import NodeModels, RenderError, ScopedToolGateway, SlotExtractor
from engine.runtime.phrasing import phrasing_input
from engine.runtime.services import NodeServices, VisitScope, WakeContext

_ATTACHMENTS = TypeAdapter(tuple[StoredAttachment, ...])


class WalkerNodeContext:
    def __init__(
        self,
        *,
        graph: CompiledGraph,
        node: CompiledNode,
        traversal_id: TraversalId,
        frame: Frame,
        frame_depth: int,
        visit_seq: int,
        now: datetime,
        ids: IdGenerator,
        wake: WakeContext,
        services: NodeServices,
        case_id: CaseId | None = None,
        conversation_id: ConversationId | None = None,
        allow_prefetch_data: bool = True,
        answer: Turn | None = None,
        prompt_state: Mapping[str, JsonValue] | None = None,
        signal: StoredSignal | None = None,
        stack: Sequence[Frame] = (),
    ) -> None:
        self._graph = graph
        self._node = node
        self._traversal_id = traversal_id
        self._case_id = case_id
        self._conversation_id = conversation_id
        self._allow_prefetch_data = allow_prefetch_data
        self._frame = frame
        self._frame_depth = frame_depth
        self._visit_seq = visit_seq
        self._now = now
        self._ids = ids
        self._wake = wake
        self._services = services
        self._answer = answer
        self._prompt_state = prompt_state or {}
        self._signal = signal
        self._stack = stack

    @property
    def graph(self) -> CompiledGraph:
        return self._graph

    @property
    def node(self) -> CompiledNode:
        return self._node

    @property
    def traversal_id(self) -> TraversalId:
        return self._traversal_id

    @property
    def visit_seq(self) -> int:
        return self._visit_seq

    @property
    def frame_depth(self) -> int:
        return self._frame_depth

    @property
    def now(self) -> datetime:
        return self._now

    @property
    def ids(self) -> IdGenerator:
        return self._ids

    @property
    def answer(self) -> Turn | None:
        return self._answer

    @property
    def prompt_state(self) -> Mapping[str, JsonValue]:
        return self._prompt_state

    @property
    def signal(self) -> StoredSignal | None:
        return self._signal

    @property
    def extractor(self) -> SlotExtractor:
        return self._services.extractor

    @property
    def attempt(self) -> int:
        return self._frame.attempts.get(self._node.id, 0)

    @property
    def turn(self) -> Turn | None:
        return self._wake.turn

    @property
    def returned(self) -> SubgraphReturn | None:
        return self._frame.returned

    @property
    def facts(self) -> Mapping[str, Fact]:
        return self._frame.ctx

    @property
    def tools(self) -> ScopedToolGateway | None:
        factory = self._services.tool_scope
        return factory(self._scope()) if factory is not None else None

    @property
    def models(self) -> NodeModels | None:
        factory = self._services.model_scope
        return factory(self._scope()) if factory is not None else None

    def is_fresh(self, slot: str) -> bool:
        fact = self._frame.ctx.get(slot)
        return fact is not None and fact.is_fresh(
            now=self._now, wake_started_at=self._wake.started_at
        )

    def placed(self, slot: str | None = None) -> PlacedAnswer | None:
        key = question_key(self._graph.id, self._node.id)
        found = self._wake.placed.get(key if slot is None else message_value_key(key, slot))
        if found is None or not found.is_fresh(self._now):
            return None
        return None if found.given and self._run_holds(found.value) else found

    def _run_holds(self, value: str) -> bool:
        """A frame of the run already holds `value`: as an input, or in `ctx`. A value
        carried into `ctx` at the start that no question has used yet is not counted (the
        run was handed it; it has not taken it)."""
        frames = (*(f for f in self._stack if f is not self._frame), self._frame)
        return any(
            not isinstance(fact.value, bool) and str(fact.value) == value
            for frame in frames
            for fact in (*filter(_taken, frame.ctx.values()), *frame.inputs.values())
        )

    def fresh_fact(self, path: str) -> Fact | None:
        root, _, name = path.partition(".")
        if "." in name or root not in ("ctx", "input"):
            return None
        fact = (self._frame.ctx if root == "ctx" else self._frame.inputs).get(name)
        if fact is None or not fact.is_fresh(now=self._now, wake_started_at=self._wake.started_at):
            return None
        return fact

    def activation(self, *, local: Mapping[str, Value | Unknown] | None = None) -> Activation:
        return Activation(
            ctx=self._values(self._frame.ctx),
            params=dict(self._graph.spec.params),
            input=self._values(self._frame.inputs),
            turn=self._wake.turn.as_value() if self._wake.turn is not None else UNKNOWN,
            conversation=self._wake.conversation,
            traversal={"id": str(self._traversal_id)},
            now=self._now,
            local=dict(local or {}),
        )

    def evaluate(
        self, key: str, *, local: Mapping[str, Value | Unknown] | None = None
    ) -> Value | Unknown:
        return self.evaluate_expr(self._node.expr(key), local=local)

    def evaluate_expr(
        self, expr: CompiledExpr, *, local: Mapping[str, Value | Unknown] | None = None
    ) -> Value | Unknown:
        return self._services.expressions.evaluate(expr, self.activation(local=local))

    def new_fact(
        self,
        path: str,
        value: Value,
        *,
        tool_call_id: UUID | None = None,
        source: FactSource | None = None,
        observed_at: datetime | None = None,
    ) -> Fact:
        declared = self._graph.spec.context.get(ctx_slot(path))
        provenance = observation(declared, observed_at or self._now)
        return Fact(
            value,
            replace(provenance, source=source or provenance.source, tool_call_id=tool_call_id),
        )

    def render(self, response_id: str, *, item: Value = None) -> RenderedMessage | RenderError:
        response = self._graph.responses.get(response_id)
        if response is None:
            return RenderError(f"unknown response '{response_id}'")
        variables = dict(self.activation().variables())
        variables["item"] = item
        text = self._services.renderer.render(
            response, variables, language=self._services.language, channel=self._services.channel
        )
        if isinstance(text, RenderError):
            return text
        attachments: tuple[StoredAttachment, ...] = ()
        if response.attachments is not None:
            try:
                attachments = _ATTACHMENTS.validate_python(self.evaluate_expr(response.attachments))
            except ValidationError:
                return RenderError(f"invalid stored attachments for response '{response_id}'")
        phrased = response.spec.mode is ResponseMode.LLM_PHRASED
        return RenderedMessage(
            response_id=response_id,
            text=text,
            mode=response.spec.mode.value,
            attachments=attachments,
            phrasing=phrasing_input(self._graph, response, variables, self._frame.ctx)
            if phrased
            else None,
        )

    def _values(self, facts: Mapping[str, Fact]) -> dict[str, Value | Unknown]:
        started = self._wake.started_at
        return {
            slot: fact.value
            if fact.is_fresh(now=self._now, wake_started_at=started)
            else Unknown(f"{slot} is stale")
            for slot, fact in facts.items()
        }

    def _scope(self) -> VisitScope:
        return VisitScope(
            traversal_id=self._traversal_id,
            visit_seq=self._visit_seq,
            graph=self._graph,
            node=self._node,
            case_id=self._case_id,
            turn_id=self._wake.turn.id if self._wake.turn is not None else None,
            conversation_id=self._conversation_id,
            contact=self._wake.contact,
            caller_address=self._wake.caller_address,
            turn_session_id=self._wake.turn_session_id,
            allow_prefetch_data=self._allow_prefetch_data,
            prefetch_max_ages=self._prefetch_max_ages(),
        )

    def _prefetch_max_ages(self) -> dict[str, float]:
        node = self._node.spec
        limits: dict[str, float] = {}
        if isinstance(node, FetchSpec):
            for call in node.calls.values():
                if call.save_as is None:
                    continue
                slot = self._graph.spec.context.get(ctx_slot(call.save_as))
                if slot is None or slot.freshness is None:
                    continue
                age = freshness_max_age(slot.freshness)
                seconds = age.total_seconds() if age is not None else 0.0
                limits[call.tool] = min(limits.get(call.tool, seconds), seconds)
        return limits


def _taken(fact: Fact) -> bool:
    carried = fact.provenance.carried
    return carried is None or carried.used
