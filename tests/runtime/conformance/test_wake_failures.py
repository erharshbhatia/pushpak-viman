"""A wake that keeps raising ends the traversal (review PR3 #6): the failures of
consecutive wakes are counted per traversal, reset by any checkpoint, and at the limit the
traversal fails with `WAKE_FAILED_REPEATEDLY` and the customer gets a plain apology."""

from datetime import timedelta
from typing import ClassVar

import pytest

from engine.domain.outcome import Completed
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.set import SetSpec
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import NodeResult
from tests.runtime.conftest import HarnessFactory
from tests.runtime.crash import ExecutorBug
from tests.runtime.harness import Harness

LEASE = timedelta(seconds=31)


class FlakySet:
    """The core `SET`, except that it raises `ExecutorBug` for the first `failures` visits
    (every visit when `failures` is None)."""

    spec: ClassVar[type[NodeSpecBase]] = SetSpec

    def __init__(self, failures: int | None) -> None:
        self.failures = failures
        self.calls = 0

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        self.calls += 1
        if self.failures is None or self.calls <= self.failures:
            raise ExecutorBug(f"bug at {ctx.node.id}")
        delegate = core_executor_registry().get(spec)
        assert delegate is not None
        return await delegate.execute(spec, ctx)


def _registry(flaky: FlakySet) -> ExecutorRegistry:
    return core_executor_registry().with_overrides([flaky])


async def _into_the_poison_node(h: Harness) -> TraversalId:
    """Start the toy survey and send the answer that reaches the raising `SET` (wake 1)."""
    tid = (await h.start()).traversal_id
    await h.runtime.deliver_turn(tid, h.turn("Asha"))
    with pytest.raises(ExecutorBug):
        await h.runtime.deliver_turn(tid, h.turn(button="yes"))
    return tid


def _failed_events(h: Harness) -> list[Completed]:
    return [
        e.outcome
        for e in h.listener.events
        if isinstance(e.outcome, Completed) and e.outcome.status == "FAILED"
    ]


async def test_a_visit_that_keeps_raising_fails_the_traversal_after_n_wakes(
    make_harness: HarnessFactory,
) -> None:
    flaky = FlakySet(failures=None)
    async with make_harness(executors=_registry(flaky)) as h:
        tid = await _into_the_poison_node(h)
        for _ in range(2):  # wakes 2 and 3 are recoveries
            await h.advance(LEASE)
        failed = await h.traversal(tid)
        calls_at_limit = flaky.calls
        for _ in range(3):
            await h.advance(LEASE)
        later = await h.traversal(tid)
    assert calls_at_limit == 3
    assert flaky.calls == 3
    assert failed.status is TraversalStatus.FAILED
    assert later.status is TraversalStatus.FAILED
    (event,) = _failed_events(h)
    assert event.reason == "WAKE_FAILED_REPEATEDLY"
    assert [m.text for m in event.messages] != []


async def test_a_successful_checkpoint_resets_the_failure_count(
    make_harness: HarnessFactory,
) -> None:
    flaky = FlakySet(failures=2)
    async with make_harness(executors=_registry(flaky)) as h:
        tid = await _into_the_poison_node(h)
        after_one = await h.traversal(tid)
        await h.advance(LEASE)  # failure 2
        after_two = await h.traversal(tid)
        await h.advance(LEASE)  # succeeds: the walk goes on to the next question
        after_success = await h.traversal(tid)
    assert after_one.wake_failures == 1
    assert after_two.wake_failures == 2
    assert after_success.wake_failures == 0
    assert after_success.status is TraversalStatus.AWAITING_INPUT
    assert _failed_events(h) == []


async def test_the_limit_is_a_setting_and_a_turn_wake_hits_it_too(
    make_harness: HarnessFactory,
) -> None:
    flaky = FlakySet(failures=None)
    async with make_harness(executors=_registry(flaky), runtime={"max_wake_failures": 1}) as h:
        tid = (await h.start()).traversal_id
        await h.runtime.deliver_turn(tid, h.turn("Asha"))
        outcome = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        failed = await h.traversal(tid)
    assert isinstance(outcome, Completed)
    assert outcome.status == "FAILED"
    assert outcome.reason == "WAKE_FAILED_REPEATEDLY"
    assert flaky.calls == 1
    assert failed.status is TraversalStatus.FAILED
