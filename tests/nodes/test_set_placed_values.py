"""Message values: a SET whose own expression reading the
message yields nothing uses the value the placement reading found, once; it never replaces
a computed value, never fills a slot that is not a CUSTOMER message value, and refuses a
value the borrowed pattern refuses."""

from dataclasses import replace
from datetime import timedelta

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource
from engine.domain.placement import PlacedAnswer
from engine.nodes.results import Follow
from engine.nodes.set import SetExecutor
from tests.nodes.support import NOW, ROOT_HEADER, compile_graph, context, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  ref: {type: string, source: CUSTOMER}
  fed: {type: string, source: ENTERPRISE}
  other: {type: string, source: CUSTOMER}
  code: {type: string, source: CUSTOMER}
entry: read
nodes:
  read:
    type: SET
    set:
      ctx.ref: "turn.text == 'ref 1234' ? '12' + '34' : ''"
      ctx.code: "turn.text.matches('urgent') ? 'URGENT' : ''"
      ctx.fed: "has(turn.text) ? '' : ''"
      ctx.other: "''"
    edges: {next: ask_ref}
  ask_ref:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    edges: {next: end, exhausted: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which?"}}}
"""
)


def placed(label: str = "", **values: str) -> dict[str, PlacedAnswer]:
    found: dict[str, PlacedAnswer] = {}
    for slot, value in values.items():
        key = f"g/read#{slot}"
        found[key] = PlacedAnswer(
            key=key,
            value=value,
            observed_at=NOW - timedelta(minutes=1),
            max_age=timedelta(hours=1),
            label=label,
        )
    return found


async def run(
    text: str, found: dict[str, PlacedAnswer], ctx: dict[str, Fact] | None = None
) -> Follow:
    node_ctx = context(GRAPH, "read", answer=turn(text), placed=found, ctx=ctx)
    result = await SetExecutor().execute(GRAPH.node("read").spec, node_ctx)
    assert isinstance(result, Follow)
    return result


async def test_an_empty_message_value_takes_the_placed_value_marked_used() -> None:
    result = await run("invoice for 5678", placed(ref="5678"))
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == "5678"
    assert saved.provenance.source is FactSource.CUSTOMER
    carried = saved.provenance.carried
    assert carried is not None
    assert carried.origin is CarriedFrom.PLACEMENT
    assert carried.used
    assert carried.ref == "g/read#ref"
    assert result.audit == {"placed_values": ["ref"], "placed_labels": {"ref": ""}}
    assert result.messages == ()


async def test_a_used_value_is_audited_with_its_masked_label_never_said() -> None:
    """What was used goes to the visit audit (masked), never to the customer."""
    result = await run("invoice for 5678", placed(label="••••5678", ref="5678"))
    assert result.messages == ()
    assert result.audit == {"placed_values": ["ref"], "placed_labels": {"ref": "••••5678"}}
    computed = await run("ref 1234", placed(label="••••5678", ref="5678"))
    assert computed.messages == ()
    assert computed.audit == {}


async def test_a_value_the_workflow_computed_is_never_replaced() -> None:
    result = await run("ref 1234", placed(ref="5678"))
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == "1234"
    assert saved.provenance.carried is None


async def test_a_placed_value_the_borrowed_pattern_refuses_is_not_used() -> None:
    result = await run("invoice for 56789", placed(ref="56789"))
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == ""


async def test_only_customer_message_values_are_filled() -> None:
    result = await run("x", placed(fed="5678", other="5678", code="5678"))
    assert {k: v.value for k, v in result.writes.items() if v is not None} == {
        "ctx.ref": "",
        "ctx.code": "",
        "ctx.fed": "",
        "ctx.other": "",
    }


async def test_a_placed_value_is_used_once() -> None:
    found = placed(ref="5678")
    first = context(GRAPH, "read").new_fact("ctx.ref", "5678").provenance
    mark = Carried(origin=CarriedFrom.PLACEMENT, ref="g/read#ref", used=True)
    held = Fact("5678", replace(first, carried=mark))
    result = await run("invoice again", found, ctx={"ref": held})
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == ""


def test_a_set_that_only_picks_a_code_from_the_message_is_not_a_message_value() -> None:
    from engine.graph.analysis.message_values import message_values

    assert [v.slot for v in message_values(GRAPH, "read")] == ["ref"]
