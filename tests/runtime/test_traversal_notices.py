"""Every ending and every handoff is written as a notice in its own unit of work, and
the worker tells the connector's hook with retries until it takes it."""

from datetime import timedelta

from engine.domain.outcome import OUTCOME_ADAPTER, Completed, NeedInput
from engine.domain.traversal import TraversalId
from engine.domain.traversal_notice import NoticeKind, NoticeStatus, TraversalNotice
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import NOTICES, Harness


class Hook:
    """Records each notice; fails the first `failures` calls."""

    def __init__(self, failures: int = 0) -> None:
        self.told: list[TraversalNotice] = []
        self.calls = 0
        self._failures = failures

    async def __call__(self, notice: TraversalNotice) -> None:
        self.calls += 1
        if self.calls <= self._failures:
            raise RuntimeError("the backend is down")
        self.told.append(notice)


async def _finish_toy_survey(h: Harness, traversal_id: TraversalId) -> None:
    """Answer every question, then let the cool-down timer end the survey at `DONE`."""
    for turn in (h.turn("Asha"), h.turn(button="yes"), h.turn("5")):
        await h.runtime.deliver_turn(traversal_id, turn)
    await h.advance(timedelta(seconds=11))


async def _notices(h: Harness, traversal_id: TraversalId) -> list[TraversalNotice]:
    async with h.container.uow_factory() as uow:
        return await uow.traversal_notices.list_for_traversal(traversal_id, limit=10)


async def test_a_completed_traversal_is_told_once_after_it_commits(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook()
    async with make_harness(traversal_notice=hook) as h:
        started = await h.start()
        assert isinstance(started.outcome, NeedInput)
        await h.tick()
        assert await _notices(h, started.traversal_id) == []  # waiting is not an end

        await _finish_toy_survey(h, started.traversal_id)
        await h.tick()  # a later tick sends nothing again

        [notice] = hook.told
        # The root graph, not the toy_rating subgraph that completed inside it.
        assert (notice.graph_id, notice.graph_version) == ("toy_survey", 1)
        assert (notice.kind, notice.end_status, notice.outcome) == (
            NoticeKind.ENDED,
            "COMPLETED",
            "DONE",
        )
        assert notice.chat_status is None  # its ending states none
        assert notice.dedupe_key == f"{started.traversal_id}:ended"
        # The runtime harness wires no conversation: the connector decides what to do without one.
        assert (notice.conversation_id, notice.channel, notice.turn_session_id) == (
            None,
            None,
            None,
        )
        [stored] = await _notices(h, started.traversal_id)
        assert (stored.status, stored.attempts) == (NoticeStatus.SENT, 1)


def test_a_stored_outcome_has_a_chat_status_only_when_stated() -> None:
    """An engine without the field refuses it, so it is left out while no ending states one."""
    ended = Completed(status="COMPLETED", outcome="SHOWN")
    assert "chat_status" not in OUTCOME_ADAPTER.dump_python(ended, mode="json")
    stated = Completed(status="COMPLETED", outcome="SHOWN", chat_status="RESOLVED")
    stored = OUTCOME_ADAPTER.dump_python(stated, mode="json")
    assert stored["chat_status"] == "RESOLVED"
    assert OUTCOME_ADAPTER.validate_python(stored) == stated


async def test_a_failed_wake_is_told_as_failed(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness(traversal_notice=hook, runtime={"visit_budget": 1}) as h:
        started = await h.start()
        await h.tick()
        [notice] = hook.told
        assert notice.traversal_id == started.traversal_id
        assert (notice.end_status, notice.outcome) == ("FAILED", None)
        assert notice.reason


async def test_a_cancel_is_told_as_cancelled_with_its_reason(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness(traversal_notice=hook) as h:
        started = await h.start()
        await h.runtime.cancel(started.traversal_id, "customer request")
        await h.tick()
        [notice] = hook.told
        assert (notice.end_status, notice.outcome, notice.reason) == (
            "CANCELLED",
            None,
            "customer request",
        )


async def test_a_handoff_is_told_once_and_then_its_end(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness(traversal_notice=hook, graphs_dir=NOTICES) as h:
        started = await h.start("hands_over@1")
        await h.tick()
        await h.tick()
        [handed] = hook.told
        assert (handed.kind, handed.end_status, handed.reason) == (
            NoticeKind.HANDED_OFF,
            None,
            "CUSTOMER_REQUEST",
        )
        assert handed.dedupe_key.startswith(f"{started.traversal_id}:handoff:")

        await h.advance(timedelta(minutes=16))  # the SLA runs out; the graph completes
        await h.tick()
        assert [(n.kind, n.end_status, n.outcome, n.chat_status) for n in hook.told] == [
            (NoticeKind.HANDED_OFF, None, None, None),
            (NoticeKind.ENDED, "COMPLETED", "HANDED_OFF", "ESCALATED"),  # as its ending states
        ]


async def test_a_failing_hook_is_retried_with_backoff_until_it_takes_the_notice(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook(failures=2)
    async with make_harness(traversal_notice=hook) as h:
        started = await h.start()
        await _finish_toy_survey(h, started.traversal_id)  # attempt 1 fails
        [first] = await _notices(h, started.traversal_id)
        assert (first.status, first.attempts) == (NoticeStatus.FAILED, 1)
        assert first.last_error == "RuntimeError: the backend is down"

        await h.advance(timedelta(seconds=4))  # not due yet (5 s)
        assert hook.calls == 1
        await h.advance(timedelta(seconds=1))  # attempt 2 fails; next in 10 s
        await h.advance(timedelta(seconds=9))
        assert hook.calls == 2
        await h.advance(timedelta(seconds=1))  # attempt 3 is taken
        assert [n.outcome for n in hook.told] == ["DONE"]
        view = await h.runtime.get(started.traversal_id)
        assert view is not None
        assert view.status.value == "COMPLETED"  # the ending never waited for the hook


async def test_a_notice_is_given_up_after_its_last_attempt(make_harness: HarnessFactory) -> None:
    hook = Hook(failures=10)
    async with make_harness(
        traversal_notice=hook, runtime={"traversal_notice_max_attempts": 2}
    ) as h:
        started = await h.start()
        await _finish_toy_survey(h, started.traversal_id)
        await h.advance(timedelta(seconds=5))
        await h.advance(timedelta(hours=2))
        [dead] = await _notices(h, started.traversal_id)
        assert (dead.status, dead.attempts, hook.calls) == (NoticeStatus.DEAD, 2, 2)


async def test_without_a_hook_no_notice_is_written(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        started = await h.start()
        await _finish_toy_survey(h, started.traversal_id)
        assert await _notices(h, started.traversal_id) == []
