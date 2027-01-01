"""`ScopedTools`: the gateway narrowed to the tools one node declares, for one visit
(implements `engine.nodes.ports.ScopedToolGateway`; the FETCH/ACT executors call through it).

Reads get a `tool_call_id` before the call, so the evidence row the sink writes and the facts
the executor saves cite the same id. Writes go through the ACT protocol;
`correlate` through the correlation registrar. Both are optional so the gateway can be used
without storage (tests, validation).
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from pydantic import BaseModel

from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId
from engine.graph.tools import Callback
from engine.tools.act_protocol import ActProtocol
from engine.tools.correlation import CorrelationRegistrar
from engine.tools.errors import ToolErrorCategory
from engine.tools.gateway import ToolGateway
from engine.tools.results import ActOutcome, ActStatus, CallScope, Correlated, ToolResult
from engine.tools.sdk import OperationSpec


class ScopedTools:
    def __init__(
        self,
        gateway: ToolGateway,
        *,
        tools: frozenset[str],
        scope: CallScope,
        ids: IdGenerator | None = None,
        prefetch_max_ages: Mapping[str, float] | None = None,
        act: ActProtocol | None = None,
        correlations: CorrelationRegistrar | None = None,
    ) -> None:
        self._gateway = gateway
        self._tools = tools
        self._scope = scope
        self._ids = ids
        self._prefetch_max_ages = prefetch_max_ages or {}
        self._act = act
        self._correlations = correlations

    @property
    def tools(self) -> frozenset[str]:
        return self._tools

    async def call(
        self,
        name: str,
        request: Mapping[str, object] | BaseModel,
        *,
        deadline: datetime | None = None,
        scope: CallScope | None = None,
    ) -> ToolResult:
        """Call a declared tool; `scope` overrides the visit scope, `deadline` bounds retries.
        An undeclared tool fails with `NOT_READY`, uncalled."""
        effective = scope or self._scope
        if (max_age := self._prefetch_max_ages.get(name)) is not None:
            effective = replace(effective, prefetch_max_age_s=max_age)
        if deadline is not None:
            effective = replace(effective, deadline=deadline)
        if self._ids is not None and effective.tool_call_id is None:
            effective = replace(effective, tool_call_id=self._ids.new())
        if name not in self._tools:
            return await self._gateway.refuse(
                name, request, effective, message=f"{name} is not declared by this node"
            )
        result = await self._gateway.call(name, request, effective)
        recorded = effective.traversal_id is not None and effective.idempotency_key is None
        return replace(result, tool_call_id=effective.tool_call_id) if recorded else result

    async def act(
        self,
        name: str,
        request: Mapping[str, object],
        *,
        idempotency_key: str,
        deadline: datetime | None = None,
    ) -> ActOutcome:
        if name not in self._tools:
            return ActOutcome(
                status=ActStatus.FAILED,
                tool_call_id=None,
                category=ToolErrorCategory.NOT_READY,
                message=f"{name} is not declared by this node",
            )
        if self._act is None:
            return ActOutcome(
                status=ActStatus.FAILED,
                tool_call_id=None,
                category=ToolErrorCategory.NOT_READY,
                message="writes need the ACT protocol (no unit of work wired)",
            )
        scope = replace(self._scope, idempotency_key=idempotency_key, deadline=deadline)
        return await self._act.perform(name, request, scope)

    async def correlate(self, *, source: str, key: str) -> Correlated:
        traversal_id, node_id = self._scope.traversal_id, self._scope.node_id
        if self._correlations is None or traversal_id is None or node_id is None:
            raise RuntimeError("correlation needs a registrar and a traversal visit")
        return await self._correlations.register(
            source=source, key=key, traversal_id=TraversalId(traversal_id), node_id=node_id
        )

    def describe(self, name: str) -> OperationSpec | None:
        """The contract of a declared operation (for an agent's tool list); None for a tool the
        node does not declare or no connector offers to graphs."""
        operation = self._gateway.operation(name) if name in self._tools else None
        if operation is None or not operation.spec.graph_visible:
            return None
        return operation.spec

    def callbacks(self, name: str) -> tuple[Callback, ...]:
        operation = self._gateway.operation(name)
        return operation.spec.callbacks if operation is not None else ()
