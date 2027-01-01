"""MemoryUnitOfWork: snapshot on enter, merge on commit, discard on rollback.

Repositories are attached lazily as properties, mirroring `PostgresUnitOfWork`, e.g.:

    @property
    def traversals(self) -> TraversalRepository:
        return self._repository(MemoryTraversalRepository)

Isolation is snapshot-style: a transaction sees committed state as of `__aenter__` (or its
last commit/rollback) plus its own writes; conflicting row writes raise `ConcurrencyConflict`
at commit. Postgres (READ COMMITTED + row locks) can resolve some such races per statement;
repositories whose contract depends on that emulate it explicitly.
"""

from collections.abc import Callable
from types import TracebackType
from typing import Self, cast

from engine.persistence.memory.repositories.case import MemoryCaseRepository
from engine.persistence.memory.repositories.contact import MemoryContactRepository
from engine.persistence.memory.repositories.conversation import MemoryConversationRepository
from engine.persistence.memory.repositories.conversation_history import (
    MemoryConversationHistoryRepository,
)
from engine.persistence.memory.repositories.conversation_state import (
    MemoryConversationStateRepository,
)
from engine.persistence.memory.repositories.correlation import MemoryCorrelationRepository
from engine.persistence.memory.repositories.counter import MemoryCounterRepository
from engine.persistence.memory.repositories.decision import MemoryDecisionRepository
from engine.persistence.memory.repositories.event_inbox import MemoryEventInboxRepository
from engine.persistence.memory.repositories.graph import MemoryGraphRepository
from engine.persistence.memory.repositories.graph_active import MemoryActiveGraphRepository
from engine.persistence.memory.repositories.graph_check import MemoryGraphCheckRunRepository
from engine.persistence.memory.repositories.graph_draft import MemoryGraphDraftRepository
from engine.persistence.memory.repositories.graph_event import MemoryGraphEventRepository
from engine.persistence.memory.repositories.graph_test_suggestion import (
    MemoryGraphTestSuggestionRepository,
)
from engine.persistence.memory.repositories.human_task import MemoryHumanTaskRepository
from engine.persistence.memory.repositories.model_call import MemoryModelCallRepository
from engine.persistence.memory.repositories.node_visits import MemoryNodeVisitRepository
from engine.persistence.memory.repositories.outbox import MemoryOutboxRepository
from engine.persistence.memory.repositories.prefetch import MemoryPrefetchRepository
from engine.persistence.memory.repositories.saved_chat import MemorySavedChatRepository
from engine.persistence.memory.repositories.signal import MemorySignalRepository
from engine.persistence.memory.repositories.test_chat_transcript import (
    MemoryTestChatTranscriptRepository,
)
from engine.persistence.memory.repositories.test_fixture import MemoryTestFixtureRepository
from engine.persistence.memory.repositories.timer import MemoryTimerRepository
from engine.persistence.memory.repositories.tool_call import MemoryToolCallRepository
from engine.persistence.memory.repositories.traversal import MemoryTraversalRepository
from engine.persistence.memory.repositories.traversal_export import (
    MemoryTraversalExportRepository,
)
from engine.persistence.memory.repositories.traversal_notice import (
    MemoryTraversalNoticeRepository,
)
from engine.persistence.memory.repositories.turn import MemoryTurnRepository
from engine.persistence.memory.repositories.turn_result import MemoryTurnResultRepository
from engine.persistence.memory.repositories.wait import MemoryWaitRepository
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import MemoryStore, MemoryTransaction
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

__all__ = ["MemoryUnitOfWork", "TransactionSource"]


class MemoryUnitOfWork:
    """Implements `UnitOfWork` over a shared `MemoryStore`."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        self._transaction: MemoryTransaction | None = None
        self._repositories: dict[object, object] = {}

    async def __aenter__(self) -> Self:
        if self._transaction is not None:
            raise UnitOfWorkMisuse("unit of work is already active; open a new one instead")
        self._transaction = MemoryTransaction(self._store)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._transaction is not None:
            self._transaction.release()
        self._transaction = None
        self._repositories.clear()

    async def commit(self) -> None:
        transaction = self._require_transaction()
        try:
            transaction.commit()
        finally:
            # Like a failed Postgres commit, a conflict discards the transaction's writes.
            self._transaction = transaction.restart()

    async def rollback(self) -> None:
        self._transaction = self._require_transaction().restart()

    def _require_transaction(self) -> MemoryTransaction:
        if self._transaction is None:
            raise UnitOfWorkMisuse("use the unit of work inside `async with`")
        return self._transaction

    def _repository[R](self, factory: Callable[[TransactionSource], R]) -> R:
        """The repository built by `factory`, created once per unit of work."""
        self._require_transaction()
        cached = self._repositories.get(factory)
        if cached is not None:
            return cast(R, cached)
        created = factory(self._require_transaction)
        self._repositories[factory] = created
        return created

    # --- registry, case, traversal ---------------------------------------------------

    @property
    def graphs(self) -> GraphRepository:
        return self._repository(MemoryGraphRepository)

    @property
    def cases(self) -> CaseRepository:
        return self._repository(MemoryCaseRepository)

    @property
    def traversals(self) -> TraversalRepository:
        return self._repository(MemoryTraversalRepository)

    @property
    def node_visits(self) -> NodeVisitRepository:
        return self._repository(MemoryNodeVisitRepository)

    @property
    def waits(self) -> WaitRepository:
        return self._repository(MemoryWaitRepository)

    @property
    def signals(self) -> SignalRepository:
        return self._repository(MemorySignalRepository)

    @property
    def timers(self) -> TimerRepository:
        return self._repository(MemoryTimerRepository)

    @property
    def turn_results(self) -> TurnResultRepository:
        return self._repository(MemoryTurnResultRepository)

    @property
    def decisions(self) -> DecisionRepository:
        return self._repository(MemoryDecisionRepository)

    # --- integrations, identity, generic counters ------------------------------------

    @property
    def tool_calls(self) -> ToolCallRepository:
        return self._repository(MemoryToolCallRepository)

    @property
    def correlations(self) -> CorrelationRepository:
        return self._repository(MemoryCorrelationRepository)

    @property
    def contacts(self) -> ContactRepository:
        return self._repository(MemoryContactRepository)

    @property
    def counters(self) -> CounterRepository:
        return self._repository(MemoryCounterRepository)

    # --- events and humans ------------------------------------------------------------

    @property
    def event_inbox(self) -> EventInboxRepository:
        return self._repository(MemoryEventInboxRepository)

    @property
    def human_tasks(self) -> HumanTaskRepository:
        return self._repository(MemoryHumanTaskRepository)

    # --- dialogue --------------------------------------------------------------------

    @property
    def conversations(self) -> ConversationRepository:
        return self._repository(MemoryConversationRepository)

    @property
    def conversation_history(self) -> ConversationHistoryRepository:
        return self._repository(MemoryConversationHistoryRepository)

    @property
    def saved_chats(self) -> SavedChatRepository:
        return self._repository(MemorySavedChatRepository)

    @property
    def conversation_states(self) -> ConversationStateRepository:
        return self._repository(MemoryConversationStateRepository)

    @property
    def prefetch_snapshots(self) -> PrefetchRepository:
        return self._repository(MemoryPrefetchRepository)

    @property
    def turns(self) -> TurnRepository:
        return self._repository(MemoryTurnRepository)

    @property
    def outbox(self) -> OutboxRepository:
        return self._repository(MemoryOutboxRepository)

    @property
    def traversal_notices(self) -> TraversalNoticeRepository:
        return self._repository(MemoryTraversalNoticeRepository)

    @property
    def traversal_exports(self) -> TraversalExportRepository:
        return self._repository(MemoryTraversalExportRepository)

    # --- model audit ----------------------------------------------------------------

    @property
    def model_calls(self) -> ModelCallRepository:
        return self._repository(MemoryModelCallRepository)

    # --- graph builder -------------------------------------------------------------

    @property
    def graph_drafts(self) -> GraphDraftRepository:
        return self._repository(MemoryGraphDraftRepository)

    @property
    def active_graphs(self) -> ActiveGraphRepository:
        return self._repository(MemoryActiveGraphRepository)

    @property
    def graph_check_runs(self) -> GraphCheckRunRepository:
        return self._repository(MemoryGraphCheckRunRepository)

    @property
    def graph_events(self) -> GraphEventRepository:
        return self._repository(MemoryGraphEventRepository)

    @property
    def graph_test_suggestions(self) -> GraphTestSuggestionRepository:
        return self._repository(MemoryGraphTestSuggestionRepository)

    @property
    def test_fixtures(self) -> TestFixtureRepository:
        return self._repository(MemoryTestFixtureRepository)

    @property
    def test_chat_transcripts(self) -> TestChatTranscriptRepository:
        return self._repository(MemoryTestChatTranscriptRepository)
