"""A durable runtime over the P5b test graph (`fixtures/ai_nodes`), memory backend.

`models=True` wires the real model scope and the model-assisted slot extractor (live tests); `models=False` leaves them out, as a runtime without a model gateway.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from engine.bootstrap import (
    Container,
    RuntimeBundle,
    build_container,
    build_runtime,
    model_slot_extractor,
    node_model_scope,
)
from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.domain.model_call import ModelCall
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn, TurnId
from engine.domain.visit import NodeVisit
from engine.runtime.port import Started, StartRequest
from engine.settings import LoggingSettings, RuntimeSettings, Settings
from tests.graph_fixtures import load_registry

GRAPHS = Path(__file__).parent / "fixtures" / "ai_nodes"
GRAPH = "complaint_intake@1"


@dataclass
class AiNodesRig:
    container: Container
    bundle: RuntimeBundle

    async def start(self) -> Started:
        case_id = CaseId(self.container.ids.new())
        async with self.container.uow_factory() as uow:
            await uow.cases.open(
                Case(
                    case_id=case_id,
                    tenant_id=self.container.settings.runtime.tenant_id,
                    status=CaseStatus.OPEN,
                    owner=CaseOwner.AUTOMATION,
                    priority=3,
                    version=1,
                    opened_at=self.container.clock.now(),
                )
            )
            await uow.commit()
        started = await self.bundle.runtime.start_traversal(
            StartRequest(graph=GRAPH, case_id=case_id)
        )
        assert isinstance(started, Started), started
        return started

    def turn(self, text: str) -> Turn:
        return Turn(id=TurnId(self.container.ids.new()), text=text)

    async def visits(self, traversal_id: TraversalId) -> list[NodeVisit]:
        async with self.container.uow_factory() as uow:
            page = await uow.node_visits.list_for_traversal(traversal_id, limit=100)
        return list(page.items)

    async def model_calls(self, traversal_id: TraversalId) -> list[ModelCall]:
        async with self.container.uow_factory() as uow:
            page = await uow.model_calls.list_for_traversal(traversal_id, limit=100)
        return list(page.items)


@asynccontextmanager
async def ai_nodes_rig(*, models: bool) -> AsyncIterator[AiNodesRig]:
    logging = LoggingSettings(level="WARNING")
    runtime = RuntimeSettings(busy_wait_s=0.0)
    # Live runs read GOOGLE_API_KEY from .env; runs without models ignore the developer's .env.
    settings = (
        Settings(logging=logging, runtime=runtime)
        if models
        else Settings(_env_file=None, logging=logging, runtime=runtime)
    )
    container = build_container(settings, persistence="memory", configure_logs=False)
    bundle = build_runtime(
        container,
        load_registry(GRAPHS),
        model_scope=node_model_scope(container) if models else None,
        extractor=model_slot_extractor() if models else None,
    )
    try:
        yield AiNodesRig(container=container, bundle=bundle)
    finally:
        await container.aclose()
