"""SET, BRANCH, DECIDE, COMPLETE, FAIL executors with a real `NodeContext` (no storage)."""

from datetime import timedelta
from decimal import Decimal

from engine.domain.facts import Fact, FactSource, Provenance
from engine.graph.spec.nodes.branch import BranchSpec
from engine.graph.spec.nodes.complete import CompleteSpec
from engine.graph.spec.nodes.decide import DecideSpec
from engine.graph.spec.nodes.fail import FailSpec
from engine.graph.spec.nodes.set import SetSpec
from engine.nodes.branch import BranchExecutor
from engine.nodes.complete import CompleteExecutor
from engine.nodes.decide import DecideExecutor
from engine.nodes.fail import FailExecutor
from engine.nodes.results import Complete, Fail, Follow
from engine.nodes.set import SetExecutor
from tests.nodes.support import NOW, ROOT_HEADER, compile_graph, context, fact

GRAPH = compile_graph(
    ROOT_HEADER
    + """
params: {limit: 3}
context:
  count: {type: int, source: COMPUTED}
  items: {type: "list<int>", source: ENTERPRISE, freshness: NEAR}
  first_item: {type: int, source: COMPUTED}
  route: {type: string, source: COMPUTED}
  lock: {type: local.Lock, source: COMPUTED}
types:
  Lock:
    fields:
      locked: {type: bool}
entry: bump
nodes:
  bump:
    type: SET
    set: {ctx.count: "has(ctx.count) ? ctx.count + 1 : 1", ctx.first_item: "first(ctx.items)"}
    edges: {next: route}
  route:
    type: BRANCH
    switch: ctx.route
    edges: {A: end, B: end, default: end, unknown: end}
  check:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.count >= params.limit", to: end}
        - {to: bump}
  decide:
    type: DECIDE
    policy: lockout
    save_as: ctx.lock
    edges: {next: end, unknown: end}
  end:
    type: COMPLETE
    outcome: DONE
    output: {count: ctx.count, doubled: "ctx.count * 2"}
  broken:
    type: FAIL
    reason: "'bad state ' + string(ctx.count)"
policies:
  lockout:
    output: {locked: {type: bool}}
    rules:
      - {id: L1, when: "ctx.count >= params.limit", then: {locked: "true"}}
      - {id: L2, when: "ctx.count >= 0", then: {locked: "false"}}
    on_unknown: {locked: "true"}
"""
)


async def test_set_assigns_simultaneously_and_clears_unknown_results() -> None:
    ctx = context(
        GRAPH, "bump", ctx={"count": fact(2), "items": fact([], source=FactSource.ENTERPRISE)}
    )
    result = await SetExecutor().execute(GRAPH.node("bump").spec, ctx)
    assert isinstance(result, Follow)
    assert result.label == "next"
    written = result.writes["ctx.count"]
    assert written is not None
    assert written.value == 3
    assert written.provenance.source is FactSource.COMPUTED
    assert result.writes["ctx.first_item"] is None


async def test_new_facts_take_source_and_freshness_from_the_context_declaration() -> None:
    made = context(GRAPH, "bump").new_fact("ctx.items", [1])
    assert made.provenance.source is FactSource.ENTERPRISE
    assert made.provenance.max_age == timedelta(seconds=60)
    assert made.provenance.observed_at == NOW


async def test_a_stale_fact_reads_as_unknown() -> None:
    old = NOW - timedelta(minutes=5)
    stale = Fact(
        [7],
        Provenance(source=FactSource.ENTERPRISE, observed_at=old, max_age=timedelta(seconds=60)),
    )
    ctx = context(GRAPH, "bump", ctx={"items": stale})
    result = await SetExecutor().execute(GRAPH.node("bump").spec, ctx)
    assert isinstance(result, Follow)
    assert result.writes["ctx.first_item"] is None
    assert ctx.is_fresh("items") is False


async def test_branch_switch_uses_the_value_as_label_else_default_or_unknown() -> None:
    spec = GRAPH.node("route").spec
    assert isinstance(spec, BranchSpec)
    chosen = await BranchExecutor().execute(spec, context(GRAPH, "route", ctx={"route": fact("B")}))
    other = await BranchExecutor().execute(spec, context(GRAPH, "route", ctx={"route": fact("Z")}))
    missing = await BranchExecutor().execute(spec, context(GRAPH, "route"))
    assert [chosen, other, missing] == [
        Follow("B", output="B"),
        Follow("default", output="Z"),
        Follow("unknown"),
    ]


async def test_branch_with_guards_leaves_the_choice_to_the_walker() -> None:
    result = await BranchExecutor().execute(GRAPH.node("check").spec, context(GRAPH, "check"))
    assert result == Follow("next")


async def test_decide_records_the_matched_rule_and_its_inputs() -> None:
    spec = GRAPH.node("decide").spec
    assert isinstance(spec, DecideSpec)
    result = await DecideExecutor().execute(spec, context(GRAPH, "decide", ctx={"count": fact(4)}))
    assert isinstance(result, Follow)
    assert result.label == "next"
    assert result.decision is not None
    assert result.decision.matched_rule == "L1"
    assert result.decision.inputs == {"ctx.count": 4, "params.limit": 3}
    assert result.decision.outcome == {"locked": True}
    lock = result.writes["ctx.lock"]
    assert lock is not None
    assert lock.value == {"locked": True}


async def test_decide_uses_on_unknown_when_a_rule_reads_unknown() -> None:
    result = await DecideExecutor().execute(GRAPH.node("decide").spec, context(GRAPH, "decide"))
    assert isinstance(result, Follow)
    assert result.label == "next"
    assert result.decision is not None
    assert result.decision.is_unknown
    assert result.decision.outcome == {"locked": True}


async def test_decide_follows_unknown_when_no_rule_matches() -> None:
    ctx = context(GRAPH, "decide", ctx={"count": fact(-1)})
    result = await DecideExecutor().execute(GRAPH.node("decide").spec, ctx)
    assert isinstance(result, Follow)
    assert result.label == "unknown"
    assert result.writes == {}
    assert result.decision is not None
    assert result.decision.matched_rule is None


async def test_complete_keeps_provenance_of_plain_ctx_outputs() -> None:
    spec = GRAPH.node("end").spec
    assert isinstance(spec, CompleteSpec)
    counted = fact(Decimal("2"), source=FactSource.ENTERPRISE)
    result = await CompleteExecutor().execute(spec, context(GRAPH, "end", ctx={"count": counted}))
    assert isinstance(result, Complete)
    assert result.outcome == "DONE"
    assert result.output["count"] is counted
    assert result.output["doubled"].value == Decimal("4")
    assert result.output["doubled"].provenance.source is FactSource.COMPUTED


async def test_fail_evaluates_its_reason() -> None:
    spec = GRAPH.node("broken").spec
    assert isinstance(spec, FailSpec)
    result = await FailExecutor().execute(spec, context(GRAPH, "broken", ctx={"count": fact(5)}))
    assert result == Fail("bad state 5")
    assert isinstance(GRAPH.node("bump").spec, SetSpec)
