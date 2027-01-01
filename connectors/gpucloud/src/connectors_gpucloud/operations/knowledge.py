"""`knowledge.*`: published help articles."""

from connectors_gpucloud.declare import KNOWLEDGE, PUBLIC, read_operation
from connectors_gpucloud.models import KnowledgeArticle, KnowledgeSearchRequest
from connectors_gpucloud.operations.base import ApiOperations, query
from engine.tools.sdk import Freshness, OperationContext, OperationOutcome


class KnowledgeOperations(ApiOperations):
    @read_operation(
        "knowledge.search",
        request=KnowledgeSearchRequest,
        response=list[KnowledgeArticle],
        freshness=Freshness.STATIC,
        title="Search the help articles",
        description="Published guidance on error codes, overheating, memory errors, restarts, "
        "quotas and cost. Use it to explain a code or to find the recommended fix. Returns an "
        "empty list when nothing matches.",
        group=KNOWLEDGE,
        identity_inputs=PUBLIC,
    )
    async def search_knowledge(
        self, request: KnowledgeSearchRequest, _: OperationContext
    ) -> OperationOutcome:
        return await self._api.read("/v1/knowledge", query(request))
