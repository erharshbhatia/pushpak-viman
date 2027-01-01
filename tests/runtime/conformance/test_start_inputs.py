"""Start inputs at start time, on memory and Postgres: each input lands in a
slot the graph accepts and passes the type, source, freshness and REALTIME checks, or the
start is refused with nothing written."""

from datetime import timedelta

import pytest

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.outcome import NeedInput
from engine.domain.traversal import TraversalStatus
from engine.expr.unknown import Value
from engine.runtime.port import Started, StartRequest
from engine.runtime.start_inputs import StartInputProblem, StartInputRejected
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import CARRIED, Harness

READING = Carried(origin=CarriedFrom.READING, ref="turn-1")


def _fact(
    h: Harness,
    value: Value,
    *,
    source: FactSource = FactSource.CUSTOMER,
    age: timedelta = timedelta(0),
    realtime: bool = False,
) -> Fact:
    observed = h.clock.now() - age
    provenance = Provenance(source=source, observed_at=observed, realtime=realtime, carried=READING)
    return Fact(value, provenance)


async def _start(h: Harness, graph: str, inputs: dict[str, Fact]) -> Started:
    case = await h.open_case()
    result = await h.runtime.start_traversal(StartRequest(graph=graph, case_id=case, inputs=inputs))
    assert isinstance(result, Started), result
    return result


async def _refused(h: Harness, graph: str, inputs: dict[str, Fact]) -> dict[str, str]:
    case = await h.open_case()
    with pytest.raises(StartInputRejected) as refused:
        await h.runtime.start_traversal(StartRequest(graph=graph, case_id=case, inputs=inputs))
    async with h.container.uow_factory() as uow:
        assert await uow.traversals.list_for_cases([case], limit=10) == []
    return {slot: problem.value for slot, problem in refused.value.problems.items()}


async def test_accepted_inputs_enter_the_root_frame_converted_and_with_the_slot_window(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        started = await _start(
            h,
            "carried@1",
            {
                "which": _fact(h, "PREVIOUS"),
                "account": _fact(h, "A-1", source=FactSource.ENTERPRISE),
            },
        )
        traversal = await h.traversal(started.traversal_id)
    ctx = traversal.frames[0].ctx
    assert ctx["which"].value == "PREVIOUS"
    assert ctx["which"].provenance.carried == READING
    assert ctx["which"].provenance.max_age is None
    assert ctx["account"].provenance.max_age == timedelta(hours=1)
    assert isinstance(started.outcome, NeedInput)


async def test_a_value_is_converted_to_the_slot_type(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        started = await _start(h, "plain@1", {"n": _fact(h, "42", source=FactSource.COMPUTED)})
        traversal = await h.traversal(started.traversal_id)
    assert traversal.status is TraversalStatus.COMPLETED
    assert traversal.frames[0].ctx["n"].value == 42


@pytest.mark.parametrize(
    ("slot", "build", "problem"),
    [
        ("live", lambda h: _fact(h, "x", source=FactSource.ENTERPRISE), "NOT_ACCEPTED"),
        ("nope", lambda h: _fact(h, "x"), "NOT_ACCEPTED"),
        ("which", lambda h: _fact(h, "LAST_YEAR"), "TYPE_MISMATCH"),
        ("account", lambda h: _fact(h, "A-1"), "SOURCE_NOT_ALLOWED"),
        ("customer_ref", lambda h: _fact(h, "C-1", age=timedelta(hours=2)), "STALE"),
        ("customer_ref", lambda h: _fact(h, "C-1", realtime=True), "STALE"),
    ],
)
async def test_an_input_that_fails_its_check_refuses_the_start(
    make_harness: HarnessFactory, slot: str, build: object, problem: str
) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        assert callable(build)
        assert await _refused(h, "carried@1", {slot: build(h)}) == {slot: problem}


async def test_a_graph_without_accepts_takes_declared_slots_but_still_checks_them(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        assert await _refused(h, "plain@1", {"n": _fact(h, "many")}) == {"n": "TYPE_MISMATCH"}
        assert await _refused(h, "plain@1", {"x": _fact(h, 1)}) == {"x": "NOT_ACCEPTED"}
        assert await _refused(h, "plain@1", {"n": _fact(h, 1)}) == {"n": "SOURCE_NOT_ALLOWED"}
        realtime = _fact(h, "x", source=FactSource.COMPUTED)
        assert await _refused(h, "plain@1", {"now_seen": realtime}) == {"now_seen": "REALTIME_SLOT"}


async def test_a_start_without_inputs_is_unchanged(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        started = await _start(h, "carried@1", {})
        traversal = await h.traversal(started.traversal_id)
    assert traversal.frames[0].ctx == {}


def test_problem_values_are_stable() -> None:
    assert [p.value for p in StartInputProblem] == [
        "NOT_ACCEPTED",
        "TYPE_MISMATCH",
        "SOURCE_NOT_ALLOWED",
        "STALE",
        "REALTIME_SLOT",
    ]


async def test_a_carried_input_passed_into_a_subgraph_skips_its_question(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=CARRIED) as h:
        started = await _start(h, "carried_sub@1", {"customer_ref": _fact(h, "C-7")})
        traversal = await h.traversal(started.traversal_id)
        visits = await h.visits(started.traversal_id)
    assert traversal.status is TraversalStatus.COMPLETED
    assert traversal.frames[0].ctx["result"].value == {"ref": "C-7"}
    skipped = [v for v in visits if v.node_id == "ask"]
    assert [v.edge_label for v in skipped] == ["next"]
    assert skipped[0].result["audit"] == {
        "prefilled": {
            "mode": "skip",
            "slot": "ref",
            "origin": "READING",
            "ref": "turn-1",
            "outcome": "skipped",
        }
    }


async def test_changing_a_confirmed_carried_value_clears_it_from_the_frame(
    make_harness: HarnessFactory,
) -> None:
    """The customer rejected the value: it must not stay readable as the answer."""
    async with make_harness(graphs_dir=CARRIED) as h:
        started = await _start(h, "confirm_ref@1", {"customer_ref": _fact(h, "C-7")})
        asked = await h.traversal(started.traversal_id)
        await h.runtime.deliver_turn(started.traversal_id, h.turn(button="change"))
        changed = await h.traversal(started.traversal_id)
        visits = await h.visits(started.traversal_id)
    assert isinstance(started.outcome, NeedInput)
    assert started.outcome.prompt.text == "Keep C-7?"
    assert asked.frames[0].ctx["customer_ref"].value == "C-7"
    assert changed.status is TraversalStatus.AWAITING_INPUT
    assert "customer_ref" not in changed.frames[0].ctx
    assert changed.frames[0].attempts == {"ask_ref": 1}
    last = visits[-1]
    assert last.result["writes"] == {"ctx.customer_ref": None}
    audit = last.result["audit"]
    assert isinstance(audit, dict)
    prefilled = audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == "changed"
