"""Runtime conformance for per-answer exits on `CHOOSE`, on memory and Postgres:
a fixed answer with its own exit follows `choice.<value>`, one without follows `next`, and the
visit log records the label taken. Node titles do not change the walk."""

from structlog.testing import capture_logs

from engine.application.traversal_report import load_traversal_report
from engine.domain.outcome import Completed, NeedInput
from engine.domain.visit import VisitStatus
from engine.entrypoints.traversal_commands import render_report
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS


async def test_a_fixed_answer_follows_its_own_exit(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("picks@1")
        assert isinstance(started.outcome, NeedInput)
        assert [o.id for o in started.outcome.options] == ["RETRY", "CHANGE", "STOP"]
        tid = started.traversal_id
        with capture_logs() as logs:
            outcome = await h.runtime.deliver_turn(tid, h.turn(button="STOP"))
        visits = await h.visits(tid)
    assert isinstance(outcome, Completed)
    assert outcome.outcome == "STOPPED"
    assert [(v.node_id, v.status, v.edge_label, v.to_node_id) for v in visits] == [
        ("pick", VisitStatus.YIELDED, None, None),
        ("pick", VisitStatus.COMPLETED, "choice.STOP", "stopped"),
        ("stopped", VisitStatus.COMPLETED, None, None),
    ]
    checkpointed = [e for e in logs if e["event"] == "visit.checkpointed"]
    assert {(e["graph_id"], e["graph_version"]) for e in checkpointed} == {("picks", 1)}
    assert [(e["node_id"], e["node_title"], e["edge_label"]) for e in checkpointed] == [
        ("pick", "Retry, change or stop?", "choice.STOP"),
        ("stopped", "Stop", None),
    ]


async def test_an_answer_without_its_own_exit_follows_next(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("picks@1")).traversal_id
        outcome = await h.runtime.deliver_turn(tid, h.turn("change"))
        visits = await h.visits(tid)
    assert isinstance(outcome, Completed)
    assert outcome.outcome == "CHANGED"
    assert ("pick", "next", "changed") in [(v.node_id, v.edge_label, v.to_node_id) for v in visits]


async def test_the_traversal_report_names_visited_nodes_by_title(
    make_harness: HarnessFactory,
) -> None:
    """Given the loaded graphs, the report (preview trace, `rengine traversal show`)
    carries each visited node's title; untitled nodes have none."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("picks@1")).traversal_id
        await h.runtime.deliver_turn(tid, h.turn(button="RETRY"))
        report = await load_traversal_report(h.container.uow_factory, tid, h.bundle.graphs)
        untitled = await load_traversal_report(h.container.uow_factory, tid)
    assert report is not None
    assert untitled is not None
    assert [(v.node_id, report.title_of(v)) for v in report.visits] == [
        ("pick", "Retry, change or stop?"),
        ("pick", "Retry, change or stop?"),
        ("again", "Try again"),
    ]
    assert 'picks:again "Try again" [COMPLETE]' in render_report(report)
    assert untitled.node_titles == {}
