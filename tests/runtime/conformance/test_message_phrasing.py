"""`LLM_PHRASED` messages of a turn wake are model-phrased before their visit's checkpoint,
outside the transaction, and the phrased text is what is enqueued; a
phrasing that fails or runs too long sends the fallback; background wakes never phrase."""

import asyncio
from dataclasses import dataclass, field

from engine.domain.outcome import RenderedMessage
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.runtime.port import StartRequest
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS, Harness

GRAPH = "phrased_reply@1"
FALLBACK = "Code received."
PHRASED = "Thanks, I have your code and I am on it."


@dataclass
class StubPhraser:
    """A stand-in for the conversation layer's model phraser (the port, not a model)."""

    text: str = PHRASED
    fail: BaseException | None = None
    hang: bool = False
    seen: list[str] = field(default_factory=list)
    turn_ids: list[TurnId | None] = field(default_factory=list)

    async def phrase(
        self, traversal_id: TraversalId, message: RenderedMessage, turn_id: TurnId | None
    ) -> str:
        self.seen.append(message.text)
        self.turn_ids.append(turn_id)
        if self.hang:
            await asyncio.sleep(3600)
        if self.fail is not None:
            raise self.fail
        return self.text


async def _answer_the_question(h: Harness) -> TurnId:
    case = await h.open_case()
    await h.open_conversation(case)
    started = await h.runtime.start_traversal(StartRequest(graph=GRAPH, case_id=case))
    turn = h.turn("ABC-1")
    await h.runtime.deliver_turn(started.traversal_id, turn)
    return turn.id


async def test_turn_wake_message_goes_out_phrased(make_harness: HarnessFactory) -> None:
    phraser = StubPhraser()
    async with make_harness(graphs_dir=BEHAVIOURS, message_phraser=phraser) as h:
        turn_id = await _answer_the_question(h)
        assert phraser.seen == [FALLBACK]
        assert phraser.turn_ids == [turn_id]
        assert await h.outbox_texts() == [PHRASED]
        keys = await h.outbox_keys()
        assert len(set(keys)) == len(keys) == 1


async def test_failed_phrasing_sends_the_fallback(make_harness: HarnessFactory) -> None:
    phraser = StubPhraser(fail=RuntimeError("model down"))
    async with make_harness(graphs_dir=BEHAVIOURS, message_phraser=phraser) as h:
        await _answer_the_question(h)
        assert await h.outbox_texts() == [FALLBACK]


async def test_phrasing_that_times_out_sends_the_fallback(make_harness: HarnessFactory) -> None:
    phraser = StubPhraser(hang=True)
    async with make_harness(
        graphs_dir=BEHAVIOURS, message_phraser=phraser, runtime={"phrasing_timeout_s": 0.05}
    ) as h:
        await _answer_the_question(h)
        assert await h.outbox_texts() == [FALLBACK]
