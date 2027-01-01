"""Model phrasing of a turn wake's `LLM_PHRASED` messages, run by the wake loop before the
visit's checkpoint.

The evidence a claim may rest on is the traversal's committed tool calls, read in a short unit
of work of their own; the model call itself holds no transaction. `Phraser` already falls back
to the rendered text when the model fails or the validator rejects the text."""

from engine.conversation.sentiment import Sentiment
from engine.domain.outcome import RenderedMessage
from engine.domain.sentiment import SentimentRecord
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.response.composer import Phraser, PhrasingScope
from engine.response.tool_evidence import tool_outcomes

MAX_EVIDENCE_CALLS = 200


class ConversationMessagePhraser:
    """Implements `engine.runtime.port.MessagePhraser`."""

    def __init__(
        self,
        *,
        phraser: Phraser,
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        sentiment: Sentiment | None = None,
    ) -> None:
        self._sentiment = sentiment or Sentiment()
        self._phraser = phraser
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id

    async def phrase(
        self, traversal_id: TraversalId, message: RenderedMessage, turn_id: TurnId | None
    ) -> str:
        async with self._uow_factory() as uow:
            page = await uow.tool_calls.list_for_traversal(traversal_id, limit=MAX_EVIDENCE_CALLS)
            answered = await uow.turns.get(turn_id) if turn_id is not None else None
        # The turn's record is stored before the run is woken.
        mood = SentimentRecord.of(answered.understanding) if answered is not None else None
        scope = PhrasingScope(
            tenant_id=self._tenant_id,
            traversal_id=traversal_id,
            tool_outcomes=tool_outcomes(page.items),
            tone=self._sentiment.tone(mood),
        )
        return await self._phraser.phrase(message, scope)
