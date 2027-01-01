"""`VisitModels`: model access for one node visit (implements `engine.nodes.ports.NodeModels`).

Adds what a node must not have to know: the tenant, the traversal and visit the audit row
links to (`ModelCallScope`), and the engine system prompt (stable cache prefix). Bootstrap
builds one per visit through the runtime's `ModelScopeFactory`.
"""

from collections.abc import Callable
from uuid import UUID

from pydantic import BaseModel

from engine.models.port import (
    AgentBudget,
    AgentRequest,
    AgentResult,
    AgentRunner,
    ModelCallScope,
    ModelClient,
    ModelPurpose,
    ModelResult,
    StructuredRequest,
)
from engine.models.prompts import AGENT_NODE_RULES, ENGINE_SYSTEM_PROMPT
from engine.models.tiers import Tier, TierTable
from engine.models.toolset import AgentToolset
from engine.nodes.ports import NodeAgentRequest, NodeModelRequest


class VisitModels:
    def __init__(
        self,
        *,
        client: ModelClient,
        agents: Callable[[], AgentRunner],
        agent_budget: AgentBudget,
        tiers: TierTable,
        tenant_id: str,
        traversal_id: UUID,
        visit_seq: int,
    ) -> None:
        self._client = client
        # Called on use: building the agent adapter imports its SDK.
        self._agents = agents
        self._agent_budget = agent_budget
        self._tiers = tiers
        self._tenant_id = tenant_id
        self._traversal_id = traversal_id
        self._visit_seq = visit_seq

    @property
    def tiers(self) -> frozenset[str]:
        return frozenset(tier.value for tier in self._tiers)

    @property
    def agent_budget(self) -> AgentBudget:
        return self._agent_budget

    async def structured[T: BaseModel](self, request: NodeModelRequest[T]) -> ModelResult[T]:
        return await self._client.structured(
            StructuredRequest(
                tier=request.tier,
                output_schema=request.output_schema,
                instructions=request.instructions,
                context=request.context,
                scope=self._scope(request.purpose, request.prompt_ref),
                system_prompt=ENGINE_SYSTEM_PROMPT,
            )
        )

    async def agent[T: BaseModel](
        self, request: NodeAgentRequest[T], tools: AgentToolset
    ) -> AgentResult[T]:
        return await self._agents().run(
            AgentRequest(
                tier=Tier.REASONING,
                output_schema=request.output_schema,
                instructions=f"{AGENT_NODE_RULES}\nGoal:\n{request.goal}",
                input=request.input,
                budget=request.budget,
                scope=self._scope(ModelPurpose.AGENT, request.prompt_ref),
                check=request.check,
            ),
            tools,
        )

    def _scope(self, purpose: ModelPurpose, prompt_ref: str) -> ModelCallScope:
        return ModelCallScope(
            tenant_id=self._tenant_id,
            purpose=purpose,
            prompt_ref=prompt_ref,
            traversal_id=self._traversal_id,
            visit_seq=self._visit_seq,
        )
