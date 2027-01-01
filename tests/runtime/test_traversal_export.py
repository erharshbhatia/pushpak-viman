"""The worker sends every traversal that changed to the connector's hook, page by page,
on a schedule, and sends a page again until the hook takes it. The active time leaves out
questions and waits that ran out."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from engine.application.traversal_export import SETTLE, ExportSchedule, TraversalExporter
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalStatus
from engine.domain.traversal_export import (
    ExportedLookup,
    ExportedTraversal,
    TraversalExportPage,
)
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS, NOTICES, Harness

INTERVAL = timedelta(hours=1)
RETRY = timedelta(minutes=5)


class Hook:
    """Records each page; fails the first `failures` calls."""

    def __init__(self, failures: int = 0) -> None:
        self.pages: list[TraversalExportPage] = []
        self._failures = failures

    async def __call__(self, page: TraversalExportPage) -> None:
        if self._failures:
            self._failures -= 1
            raise RuntimeError("the receiver is down")
        self.pages.append(page)

    @property
    def last(self) -> ExportedTraversal:
        return self.pages[-1].traversals[-1]


def _exporter(h: Harness, hook: Hook, *, page_size: int = 100) -> TraversalExporter:
    return TraversalExporter(
        hook,
        uow_factory=h.container.uow_factory,
        graphs=h.bundle.graphs,
        clock=h.clock,
        tenant_id=h.container.settings.runtime.tenant_id,
        schedule=ExportSchedule(
            interval=INTERVAL,
            retry_after=RETRY,
            timeout=timedelta(seconds=15),
            page_size=page_size,
        ),
    )


async def test_a_waiting_traversal_is_sent_and_sent_again_once_it_ended(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook()
    async with make_harness() as h:
        exporter = _exporter(h, hook)
        started = await h.start()
        began = h.clock.now()
        h.clock.advance(SETTLE)
        assert await exporter.send_due() == 1

        waiting = hook.last
        assert waiting.traversal_id == started.traversal_id
        assert (waiting.graph_id, waiting.graph_version, waiting.graph_title) == (
            "toy_survey",
            1,
            "Two-question survey",
        )
        assert waiting.status is TraversalStatus.AWAITING_INPUT
        assert waiting.reply_due_at == began + timedelta(hours=24)
        assert (waiting.outcome, waiting.ended_at, waiting.handed_off) == (None, None, False)
        # `greet` only spoke: it is not a step. No title in the graph: the id in words.
        assert [(n.key, n.title) for n in waiting.nodes] == [("ask_name", "Ask name")]
        assert hook.pages[-1].complete_until == began

        for turn in (h.turn("Asha"), h.turn(button="yes"), h.turn("5")):
            await h.runtime.deliver_turn(started.traversal_id, turn)
        await h.advance(timedelta(seconds=11))
        assert await exporter.send_due() == 0  # not due before the interval
        h.clock.advance(INTERVAL)
        assert await exporter.send_due() == 1

        ended = hook.last
        assert (ended.status, ended.outcome) == (TraversalStatus.COMPLETED, "DONE")
        assert ended.ended_at is not None
        assert ended.reply_due_at is None
        keys = [n.key for n in ended.nodes]
        assert keys[:2] == ["ask_name", "ask_likes"]
        assert keys[-1] == ended.last_node_key == "cool_down"
        # The subgraph's question carries its own graph id, so two graphs never share a key.
        assert any(key.startswith("toy_rating.") for key in keys)


async def test_nothing_new_still_reports_how_far_the_data_is_complete(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook()
    async with make_harness() as h:
        exporter = _exporter(h, hook)
        assert await exporter.send_due() == 0
        assert hook.pages == [
            TraversalExportPage(traversals=(), complete_until=h.clock.now() - SETTLE)
        ]


async def test_a_backlog_goes_page_by_page(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness() as h:
        exporter = _exporter(h, hook, page_size=2)
        ids = [(await h.start()).traversal_id for _ in range(3)]
        h.clock.advance(SETTLE)
        assert [await exporter.send_due() for _ in range(3)] == [2, 1, 0]
        assert {t.traversal_id for page in hook.pages for t in page.traversals} == set(ids)
        assert [page.complete_until is None for page in hook.pages] == [True, False]


async def test_a_change_newer_than_the_settle_time_waits(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness() as h:
        await h.start()
        assert await _exporter(h, hook).send_due() == 0


async def test_a_page_the_hook_refused_is_sent_again(make_harness: HarnessFactory) -> None:
    hook = Hook(failures=1)
    async with make_harness() as h:
        exporter = _exporter(h, hook)
        await h.start()
        h.clock.advance(SETTLE)
        assert await exporter.send_due() == 0
        assert await exporter.send_due() == 0  # not before the retry wait
        assert hook.pages == []
        h.clock.advance(RETRY)
        assert await exporter.send_due() == 1


async def test_a_handoff_is_marked(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness(graphs_dir=NOTICES) as h:
        await h.start("hands_over@1")
        h.clock.advance(SETTLE)
        await _exporter(h, hook).send_due()
        assert hook.last.handed_off
        assert hook.last.last_node_key is not None


async def test_a_traversal_without_a_conversation_has_no_chat(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook()
    async with make_harness() as h:
        await h.start()
        h.clock.advance(SETTLE)
        await _exporter(h, hook).send_due()
        assert (hook.last.turn_session_id, hook.last.channel, hook.last.language) == (
            None,
            None,
            None,
        )


async def test_a_step_its_guard_skipped_was_not_reached(
    make_harness: HarnessFactory, tmp_path: Path
) -> None:
    source = (NOTICES / "hands_over" / "graph.yaml").read_text(encoding="utf-8")
    skipped = source.replace("    type: HANDOFF\n", '    type: HANDOFF\n    guard: "false"\n')
    skipped = skipped.replace("edges: {release:", "edges: {skip: late, release:")
    (tmp_path / "hands_over").mkdir()
    (tmp_path / "hands_over" / "graph.yaml").write_text(skipped, encoding="utf-8")
    hook = Hook()
    async with make_harness(graphs_dir=tmp_path) as h:
        await h.start("hands_over@1")
        h.clock.advance(SETTLE)
        await _exporter(h, hook).send_due()
        assert hook.last.status is TraversalStatus.COMPLETED
        assert (hook.last.nodes, hook.last.last_node_key, hook.last.handed_off) == ((), None, False)


async def test_a_refused_page_comes_back_at_half_the_size(make_harness: HarnessFactory) -> None:
    hook = Hook(failures=1)
    async with make_harness() as h:
        exporter = _exporter(h, hook, page_size=2)
        for _ in range(2):
            await h.start()
        h.clock.advance(SETTLE)
        assert await exporter.send_due() == 0
        h.clock.advance(RETRY)
        assert [await exporter.send_due() for _ in range(2)] == [1, 1]


async def test_the_task_outlives_a_fault_and_stops_when_told(make_harness: HarnessFactory) -> None:
    hook = Hook()
    async with make_harness() as h:
        exporter = _exporter(h, hook)
        await h.start()
        h.clock.advance(SETTLE)
        stop, took_a_page = asyncio.Event(), asyncio.Event()
        faults = iter([RuntimeError("the database went away")])
        send_due = exporter.send_due

        async def flaky() -> int:
            for fault in faults:
                raise fault
            sent = await send_due()
            took_a_page.set()
            return sent

        exporter.send_due = flaky  # type: ignore[method-assign]
        task = asyncio.create_task(exporter.run(poll_interval_s=0.01, stop=stop))
        async with asyncio.timeout(20):
            await took_a_page.wait()
            stop.set()
            await task
        assert len(hook.last.nodes) == 1


async def test_lookups_are_sent_without_what_was_asked_or_answered(
    make_harness: HarnessFactory,
) -> None:
    hook = Hook()
    async with make_harness() as h:
        started = await h.start()
        read = ToolCallRecord(
            tool_call_id=uuid4(),
            tenant_id=h.container.settings.runtime.tenant_id,
            traversal_id=started.traversal_id,
            visit_seq=1,
            node_id="look_up",
            operation="toy.find",
            op_class=ToolOpClass.READ,
            idempotency_key=None,
            status=ToolCallStatus.FAILED,
            request={"mobile": "5550000001"},
            response={"message": "no such customer"},
            error_category="TRANSIENT",
            latency_ms=3200,
            started_at=h.clock.now(),
            completed_at=h.clock.now(),
        )
        write = replace(
            read,
            tool_call_id=uuid4(),
            operation="toy.save",
            op_class=ToolOpClass.WRITE_IDEMPOTENT,
            idempotency_key="key",
            status=ToolCallStatus.PENDING,
            response=None,
            error_category=None,
            latency_ms=None,
            completed_at=None,
        )
        async with h.container.uow_factory() as uow:
            await uow.tool_calls.record(read)
            await uow.tool_calls.begin(write)
            await uow.commit()
        h.clock.advance(SETTLE)
        await _exporter(h, hook).send_due()
        assert hook.last.lookups == (
            ExportedLookup(operation="toy.find", error_category="TRANSIENT", latency_ms=3200),
        )


async def _send_all(h: Harness, hook: Hook) -> ExportedTraversal:
    h.clock.advance(SETTLE)
    await _exporter(h, hook).send_due()
    return hook.last


async def test_an_answered_traversal_was_active_until_it_ended(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("asks@1")
        for reply in (h.turn("ok"), h.turn("more"), h.turn(button="yes")):
            h.clock.advance(timedelta(seconds=20))
            await h.runtime.deliver_turn(started.traversal_id, reply)
        ended_at = h.clock.now()
        sent = await _send_all(h, Hook())
        assert (sent.outcome, sent.ended_at, sent.active_until) == ("DONE", ended_at, ended_at)


async def test_a_question_nobody_answered_adds_no_active_time(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("asks@1")
        h.clock.advance(timedelta(seconds=20))
        await h.runtime.deliver_turn(started.traversal_id, h.turn("ok"))
        answered_at = h.clock.now()
        await h.advance(timedelta(minutes=5))
        sent = await _send_all(h, Hook())
        # The node's own `timeout` edge led on to a message and the end.
        assert sent.outcome == "LATE"
        assert sent.active_until == answered_at


async def test_an_expiry_that_leaves_for_the_root_adds_no_active_time(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        await h.start("asks@1")
        asked_at = h.clock.now()
        await h.advance(timedelta(hours=1))
        sent = await _send_all(h, Hook())
        assert sent.outcome == "EXPIRED"
        assert sent.active_until == asked_at


async def test_an_event_that_never_came_adds_no_active_time(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("waits@1")
        h.clock.advance(timedelta(seconds=20))
        await h.runtime.deliver_turn(started.traversal_id, h.turn(button="yes"))
        answered_at = h.clock.now()
        await h.advance(timedelta(hours=1))
        sent = await _send_all(h, Hook())
        assert sent.outcome == "TIMED_OUT"
        assert sent.active_until == answered_at
