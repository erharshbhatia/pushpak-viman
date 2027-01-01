"""PostgresUnitOfWork: one pooled connection and one transaction.

Repositories are attached lazily as properties, one per port, e.g.:

    @property
    def traversals(self) -> TraversalRepository:
        return self._repository(PostgresTraversalRepository)
"""

from collections.abc import Callable
from types import TracebackType
from typing import Self, cast

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from engine.persistence.ports.case import CaseRepository
from engine.persistence.ports.contact import ContactRepository
from engine.persistence.ports.conversation import ConversationRepository
from engine.persistence.ports.conversation_history import ConversationHistoryRepository
from engine.persistence.ports.conversation_state import ConversationStateRepository
from engine.persistence.ports.correlation import CorrelationRepository
from engine.persistence.ports.counter import CounterRepository
from engine.persistence.ports.decision import DecisionRepository
from engine.persistence.ports.errors import UnitOfWorkMisuse
from engine.persistence.ports.event_inbox import EventInboxRepository
from engine.persistence.ports.graph import GraphRepository
from engine.persistence.ports.graph_active import ActiveGraphRepository
from engine.persistence.ports.graph_check import GraphCheckRunRepository
from engine.persistence.ports.graph_draft import GraphDraftRepository
from engine.persistence.ports.graph_event import GraphEventRepository
from engine.persistence.ports.graph_test_suggestion import GraphTestSuggestionRepository
from engine.persistence.ports.human_task import HumanTaskRepository
from engine.persistence.ports.model_call import ModelCallRepository
from engine.persistence.ports.node_visits import NodeVisitRepository
from engine.persistence.ports.outbox import OutboxRepository
from engine.persistence.ports.prefetch import PrefetchRepository
from engine.persistence.ports.saved_chat import SavedChatRepository
from engine.persistence.ports.signal import SignalRepository
from engine.persistence.ports.test_chat_transcript import TestChatTranscriptRepository
from engine.persistence.ports.test_fixture import TestFixtureRepository
from engine.persistence.ports.timer import TimerRepository
from engine.persistence.ports.tool_call import ToolCallRepository
from engine.persistence.ports.traversal import TraversalRepository
from engine.persistence.ports.traversal_export import TraversalExportRepository
from engine.persistence.ports.traversal_notice import TraversalNoticeRepository
from engine.persistence.ports.turn import TurnRepository
from engine.persistence.ports.turn_result import TurnResultRepository
from engine.persistence.ports.wait import WaitRepository
from engine.persistence.postgres.repositories.case import PostgresCaseRepository
from engine.persistence.postgres.repositories.contact import PostgresContactRepository
from engine.persistence.postgres.repositories.conversation import PostgresConversationRepository
from engine.persistence.postgres.repositories.conversation_history import (
    PostgresConversationHistoryRepository,
)
from engine.persistence.postgres.repositories.conversation_state import (
    PostgresConversationStateRepository,
)
from engine.persistence.postgres.repositories.correlation import PostgresCorrelationRepository
from engine.persistence.postgres.repositories.counter import PostgresCounterRepository
from engine.persistence.postgres.repositories.decision import PostgresDecisionRepository
from engine.persistence.postgres.repositories.event_inbox import PostgresEventInboxRepository
from engine.persistence.postgres.repositories.graph import PostgresGraphRepository
from engine.persistence.postgres.repositories.graph_active import PostgresActiveGraphRepository
from engine.persistence.postgres.repositories.graph_check import (
    PostgresGraphCheckRunRepository,
)
from engine.persistence.postgres.repositories.graph_draft import PostgresGraphDraftRepository
from engine.persistence.postgres.repositories.graph_event import PostgresGraphEventRepository
from engine.persistence.postgres.repositories.graph_test_suggestion import (
    PostgresGraphTestSuggestionRepository,
)
from engine.persistence.postgres.repositories.human_task import PostgresHumanTaskRepository
from engine.persistence.postgres.repositories.model_call import PostgresModelCallRepository
from engine.persistence.postgres.repositories.node_visits import PostgresNodeVisitRepository
from engine.persistence.postgres.repositories.outbox import PostgresOutboxRepository
from engine.persistence.postgres.repositories.prefetch import PostgresPrefetchRepository
from engine.persistence.postgres.repositories.saved_chat import PostgresSavedChatRepository
from engine.persistence.postgres.repositories.signal import PostgresSignalRepository
from engine.persistence.postgres.repositories.test_chat_transcript import (
    PostgresTestChatTranscriptRepository,
)
from engine.persistence.postgres.repositories.test_fixture import PostgresTestFixtureRepository
from engine.persistence.postgres.repositories.timer import PostgresTimerRepository
from engine.persistence.postgres.repositories.tool_call import PostgresToolCallRepository
from engine.persistence.postgres.repositories.traversal import PostgresTraversalRepository
from engine.persistence.postgres.repositories.traversal_export import (
    PostgresTraversalExportRepository,
)
from engine.persistence.postgres.repositories.traversal_notice import (
    PostgresTraversalNoticeRepository,
)
from engine.persistence.postgres.repositories.turn import PostgresTurnRepository
from engine.persistence.postgres.repositories.turn_result import PostgresTurnResultRepository
from engine.persistence.postgres.repositories.wait import PostgresWaitRepository
from engine.persistence.postgres.source import ConnectionSource

__all__ = ["ConnectionSource", "PostgresUnitOfWork"]


class PostgresUnitOfWork:
    """Implements `UnitOfWork`. Postgres default isolation (READ COMMITTED) per transaction."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._connection: AsyncConnection | None = None
        self._repositories: dict[object, object] = {}

    async def __aenter__(self) -> Self:
        if self._connection is not None:
            raise UnitOfWorkMisuse("unit of work is already active; open a new one instead")
        connection = await self._engine.connect()
        try:
            await connection.begin()
        except BaseException:
            await connection.close()
            raise
        self._connection = connection
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        connection, self._connection = self._connection, None
        self._repositories.clear()
        if connection is None:
            return
        try:
            if connection.in_transaction():
                await connection.rollback()
        finally:
            await connection.close()

    async def commit(self) -> None:
        await self._require_connection().commit()

    async def rollback(self) -> None:
        await self._require_connection().rollback()

    def _require_connection(self) -> AsyncConnection:
        if self._connection is None:
            raise UnitOfWorkMisuse("use the unit of work inside `async with`")
        return self._connection

    def _repository[R](self, factory: Callable[[ConnectionSource], R]) -> R:
        """The repository built by `factory`, created once per unit of work.

        Repositories receive a connection source rather than a connection, so a repository
        used after the unit of work closed raises `UnitOfWorkMisuse`.
        """
        self._require_connection()
        cached = self._repositories.get(factory)
        if cached is not None:
            return cast(R, cached)
        created = factory(self._require_connection)
        self._repositories[factory] = created
        return created

    # --- registry, case, traversal ---------------------------------------------------

    @property
    def graphs(self) -> GraphRepository:
        return self._repository(PostgresGraphRepository)

    @property
    def cases(self) -> CaseRepository:
        return self._repository(PostgresCaseRepository)

    @property
    def traversals(self) -> TraversalRepository:
        return self._repository(PostgresTraversalRepository)

    @property
    def node_visits(self) -> NodeVisitRepository:
        return self._repository(PostgresNodeVisitRepository)

    @property
    def waits(self) -> WaitRepository:
        return self._repository(PostgresWaitRepository)

    @property
    def signals(self) -> SignalRepository:
        return self._repository(PostgresSignalRepository)

    @property
    def timers(self) -> TimerRepository:
        return self._repository(PostgresTimerRepository)

    @property
    def turn_results(self) -> TurnResultRepository:
        return self._repository(PostgresTurnResultRepository)

    @property
    def decisions(self) -> DecisionRepository:
        return self._repository(PostgresDecisionRepository)

    # --- integrations, identity, generic counters ------------------------------------

    @property
    def tool_calls(self) -> ToolCallRepository:
        return self._repository(PostgresToolCallRepository)

    @property
    def correlations(self) -> CorrelationRepository:
        return self._repository(PostgresCorrelationRepository)

    @property
    def contacts(self) -> ContactRepository:
        return self._repository(PostgresContactRepository)

    @property
    def counters(self) -> CounterRepository:
        return self._repository(PostgresCounterRepository)

    # --- model audit ----------------------------------------------------------------

    @property
    def model_calls(self) -> ModelCallRepository:
        return self._repository(PostgresModelCallRepository)

    # --- dialogue --------------------------------------------------------------------

    @property
    def conversations(self) -> ConversationRepository:
        return self._repository(PostgresConversationRepository)

    @property
    def conversation_history(self) -> ConversationHistoryRepository:
        return self._repository(PostgresConversationHistoryRepository)

    @property
    def saved_chats(self) -> SavedChatRepository:
        return self._repository(PostgresSavedChatRepository)

    @property
    def conversation_states(self) -> ConversationStateRepository:
        return self._repository(PostgresConversationStateRepository)

    @property
    def prefetch_snapshots(self) -> PrefetchRepository:
        return self._repository(PostgresPrefetchRepository)

    @property
    def turns(self) -> TurnRepository:
        return self._repository(PostgresTurnRepository)

    @property
    def outbox(self) -> OutboxRepository:
        return self._repository(PostgresOutboxRepository)

    @property
    def traversal_notices(self) -> TraversalNoticeRepository:
        return self._repository(PostgresTraversalNoticeRepository)

    @property
    def traversal_exports(self) -> TraversalExportRepository:
        return self._repository(PostgresTraversalExportRepository)

    # --- events and humans ------------------------------------------------------------

    @property
    def event_inbox(self) -> EventInboxRepository:
        return self._repository(PostgresEventInboxRepository)

    @property
    def human_tasks(self) -> HumanTaskRepository:
        return self._repository(PostgresHumanTaskRepository)

    # --- graph builder -------------------------------------------------------------

    @property
    def graph_drafts(self) -> GraphDraftRepository:
        return self._repository(PostgresGraphDraftRepository)

    @property
    def active_graphs(self) -> ActiveGraphRepository:
        return self._repository(PostgresActiveGraphRepository)

    @property
    def graph_check_runs(self) -> GraphCheckRunRepository:
        return self._repository(PostgresGraphCheckRunRepository)

    @property
    def graph_events(self) -> GraphEventRepository:
        return self._repository(PostgresGraphEventRepository)

    @property
    def graph_test_suggestions(self) -> GraphTestSuggestionRepository:
        return self._repository(PostgresGraphTestSuggestionRepository)

    @property
    def test_fixtures(self) -> TestFixtureRepository:
        return self._repository(PostgresTestFixtureRepository)

    @property
    def test_chat_transcripts(self) -> TestChatTranscriptRepository:
        return self._repository(PostgresTestChatTranscriptRepository)
