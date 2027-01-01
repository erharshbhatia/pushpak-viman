"""Unit of work: one transaction exposing every repository.

There is one attribute per repository (e.g. `traversals:
TraversalRepository`), implemented by both the Postgres and the memory unit of work.
"""

from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self

from engine.persistence.ports.case import CaseRepository
from engine.persistence.ports.contact import ContactRepository
from engine.persistence.ports.conversation import ConversationRepository
from engine.persistence.ports.conversation_history import ConversationHistoryRepository
from engine.persistence.ports.conversation_state import ConversationStateRepository
from engine.persistence.ports.correlation import CorrelationRepository
from engine.persistence.ports.counter import CounterRepository
from engine.persistence.ports.decision import DecisionRepository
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


class UnitOfWork(Protocol):
    """One transaction. Nothing is visible to other units of work until `commit()`.

    Guarantees (checked by the contract suite on both implementations):
    - leaving the `async with` block without `commit()` rolls back, including on exceptions;
    - after `commit()` the unit of work may keep working in a new transaction;
    - repositories never commit; only the unit of work does.
    """

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None:
        """Make all changes since the last commit durable and visible."""
        ...

    async def rollback(self) -> None:
        """Discard all changes since the last commit."""
        ...

    # --- registry, case, traversal ---------------------------------------------------

    @property
    def graphs(self) -> GraphRepository: ...

    @property
    def cases(self) -> CaseRepository: ...

    @property
    def traversals(self) -> TraversalRepository: ...

    @property
    def node_visits(self) -> NodeVisitRepository: ...

    @property
    def waits(self) -> WaitRepository: ...

    @property
    def signals(self) -> SignalRepository: ...

    @property
    def timers(self) -> TimerRepository: ...

    @property
    def turn_results(self) -> TurnResultRepository: ...

    @property
    def decisions(self) -> DecisionRepository: ...

    # --- integrations, identity, generic counters ------------------------------------

    @property
    def tool_calls(self) -> ToolCallRepository: ...

    @property
    def correlations(self) -> CorrelationRepository: ...

    @property
    def contacts(self) -> ContactRepository: ...

    @property
    def counters(self) -> CounterRepository: ...

    # --- events and humans ------------------------------------------------------------

    @property
    def event_inbox(self) -> EventInboxRepository: ...

    @property
    def human_tasks(self) -> HumanTaskRepository: ...

    # --- dialogue --------------------------------------------------------------------

    @property
    def conversations(self) -> ConversationRepository: ...

    @property
    def conversation_history(self) -> ConversationHistoryRepository: ...

    @property
    def saved_chats(self) -> SavedChatRepository: ...

    @property
    def conversation_states(self) -> ConversationStateRepository: ...

    @property
    def prefetch_snapshots(self) -> PrefetchRepository: ...

    @property
    def turns(self) -> TurnRepository: ...

    @property
    def outbox(self) -> OutboxRepository: ...

    @property
    def traversal_notices(self) -> TraversalNoticeRepository: ...

    @property
    def traversal_exports(self) -> TraversalExportRepository: ...

    # --- model audit ----------------------------------------------------------------

    @property
    def model_calls(self) -> ModelCallRepository: ...

    # --- graph builder -------------------------------------------------------------

    @property
    def graph_drafts(self) -> GraphDraftRepository: ...

    @property
    def active_graphs(self) -> ActiveGraphRepository: ...

    @property
    def graph_check_runs(self) -> GraphCheckRunRepository: ...

    @property
    def graph_events(self) -> GraphEventRepository: ...

    @property
    def graph_test_suggestions(self) -> GraphTestSuggestionRepository: ...

    @property
    def test_fixtures(self) -> TestFixtureRepository: ...

    @property
    def test_chat_transcripts(self) -> TestChatTranscriptRepository: ...


type UnitOfWorkFactory = Callable[[], UnitOfWork]
