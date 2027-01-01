"""SUBGRAPH, WAIT_TIMER, WAIT_EVENT executors; the slot extractor and answer readers."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from engine.domain.facts import FactSource
from engine.domain.outcome import ChoiceOption
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.timer import TimerPurpose
from engine.domain.traversal import SubgraphReturn
from engine.domain.wait import WaitKind
from engine.graph.spec.nodes.collect import SlotSpec
from engine.nodes.answers import read_choice, read_yes_no
from engine.nodes.extraction import DeterministicSlotExtractor
from engine.nodes.ports import NoSlotValue, SlotValue
from engine.nodes.results import Enter, Fail, Follow, Wait
from engine.nodes.subgraph import SubgraphExecutor
from engine.nodes.wait_event import WaitEventExecutor
from engine.nodes.wait_timer import WaitTimerExecutor
from tests.nodes.support import NOW, ROOT_HEADER, TRAVERSAL, compile_graph, context, fact, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
params: {wait: 15m}
context:
  account: {type: string, source: ENTERPRISE}
  answer: {type: string, source: COMPUTED}
  whole: {type: "map<string, string>", source: COMPUTED}
  event: {type: "map<string, string>", source: ENTERPRISE}
entry: sub_ctx
nodes:
  sub_ctx:
    type: SUBGRAPH
    graph: inner@1
    input: {acct: ctx.account, label: "'x' + 'y'"}
    save_as: ctx
    edges: {OK: end}
  sub_slot:
    type: SUBGRAPH
    graph: inner@1
    save_as: ctx.whole
    edges: {OK: end}
  nap:
    type: WAIT_TIMER
    description: a pause
    duration: params.wait
    edges: {next: end}
  await_event:
    type: WAIT_EVENT
    source: callback
    key: "'ref-' + ctx.account"
    timeout: 1h
    hints: [nudge]
    save_as: ctx.event
    edges: {next: end, timeout: end, hint.nudge: end}
  end: {type: COMPLETE, outcome: DONE}
"""
)
ACCOUNT = fact("A-1", source=FactSource.ENTERPRISE)


def stored(kind: SignalKind, source: str | None = None, **payload: str) -> StoredSignal:
    signal = Signal(kind=kind, dedupe_key="k", source=source, payload=payload)
    return StoredSignal(
        signal_id=UUID(int=5), tenant_id="t", traversal_id=TRAVERSAL, signal=signal, received_at=NOW
    )


async def test_subgraph_enters_with_inputs_keeping_provenance_of_plain_paths() -> None:
    result = await SubgraphExecutor().execute(
        GRAPH.node("sub_ctx").spec, context(GRAPH, "sub_ctx", ctx={"account": ACCOUNT})
    )
    assert isinstance(result, Enter)
    assert result.graph == "inner@1"
    assert result.inputs["acct"] is ACCOUNT
    assert result.inputs["label"].value == "xy"


async def test_subgraph_return_maps_outputs_by_save_as() -> None:
    returned = SubgraphReturn("OK", {"answer": fact("yes"), "extra": fact("dropped")})
    to_ctx = await SubgraphExecutor().execute(
        GRAPH.node("sub_ctx").spec, context(GRAPH, "sub_ctx", returned=returned)
    )
    to_slot = await SubgraphExecutor().execute(
        GRAPH.node("sub_slot").spec, context(GRAPH, "sub_slot", returned=returned)
    )
    assert isinstance(to_ctx, Follow)
    assert isinstance(to_slot, Follow)
    assert to_ctx.label == "OK"
    assert set(to_ctx.writes) == {"ctx.answer"}
    whole = to_slot.writes["ctx.whole"]
    assert whole is not None
    assert whole.value == {"answer": "yes", "extra": "dropped"}


async def test_wait_timer_requests_a_timer_and_follows_next_when_it_fires() -> None:
    requested = await WaitTimerExecutor().execute(GRAPH.node("nap").spec, context(GRAPH, "nap"))
    assert isinstance(requested, Wait)
    assert requested.request.kind is WaitKind.TIMER
    assert requested.request.timer_purpose is TimerPurpose.WAIT
    assert requested.request.duration == timedelta(minutes=15)
    assert requested.request.reason == "a pause"
    fired = context(GRAPH, "nap", signal=stored(SignalKind.TIMER_FIRED))
    assert await WaitTimerExecutor().execute(GRAPH.node("nap").spec, fired) == Follow("next")


async def test_wait_event_requests_an_event_wait_with_hints_and_timeout() -> None:
    ctx = context(GRAPH, "await_event", ctx={"account": ACCOUNT})
    requested = await WaitEventExecutor().execute(GRAPH.node("await_event").spec, ctx)
    assert isinstance(requested, Wait)
    request = requested.request
    assert (request.kind, request.event_source, request.hint_sources) == (
        WaitKind.EVENT,
        "callback",
        ("nudge",),
    )
    assert request.timer_purpose is TimerPurpose.TIMEOUT
    assert request.duration == timedelta(hours=1)
    assert request.audit == {"key": "ref-A-1"}


@pytest.mark.parametrize(
    ("signal", "label", "keeps_wait"),
    [
        (stored(SignalKind.EVENT, "callback", status="ok"), "next", False),
        (stored(SignalKind.HINT, "nudge"), "hint.nudge", True),
        (stored(SignalKind.TIMER_FIRED), "timeout", False),
    ],
)
async def test_wait_event_accepts_events_hints_and_its_timeout(
    signal: StoredSignal, label: str, keeps_wait: bool
) -> None:
    ctx = context(GRAPH, "await_event", signal=signal)
    result = await WaitEventExecutor().execute(GRAPH.node("await_event").spec, ctx)
    assert isinstance(result, Follow)
    assert (result.label, result.keeps_wait) == (label, keeps_wait)
    if label == "next":
        saved = result.writes["ctx.event"]
        assert saved is not None
        assert saved.value == {"status": "ok"}
        assert saved.provenance.source is FactSource.ENTERPRISE


async def test_wait_event_refuses_a_release_signal() -> None:
    ctx = context(GRAPH, "await_event", signal=stored(SignalKind.AGENT_RELEASE))
    assert isinstance(await WaitEventExecutor().execute(GRAPH.node("await_event").spec, ctx), Fail)


@pytest.mark.parametrize(
    ("slot", "text", "expected"),
    [
        (SlotSpec(name="n", type="int"), "I am 42 years", SlotValue(42)),
        (SlotSpec(name="n", type="decimal"), "Rs 12.5", SlotValue(Decimal("12.5"))),
        (SlotSpec(name="n", type="bool"), "yes", SlotValue(True)),
        (SlotSpec(name="n", type="enum[UPI, CARD]"), "card", SlotValue("CARD")),
        (
            SlotSpec(name="n", type="string", extract="pattern", pattern=r"\d{3}"),
            "id 12345",
            SlotValue("123"),
        ),
        (
            SlotSpec(name="n", type="string", pattern=r"id (?P<value>\w+)"),
            "my id x9",
            SlotValue("x9"),
        ),
        (
            SlotSpec(name="n", type="string", extract="model"),
            "  free text ",
            SlotValue("free text"),
        ),
        # The reading passes a value as the customer wrote it; the slot's pattern
        # matches it with spacing, dots and dashes removed (a slash the pattern uses stays).
        (
            SlotSpec(name="n", type="string", extract="pattern", pattern=r"^[5-9][0-9]{9}$"),
            "555 000-0002",
            SlotValue("5550000002"),
        ),
        (
            SlotSpec(name="n", type="string", extract="pattern", pattern=r"^[0-9]{2}/[0-9]{4}$"),
            "12 / 2026",
            SlotValue("12/2026"),
        ),
        # A dash the pattern itself uses is kept, like the slash.
        (
            SlotSpec(name="n", type="string", extract="pattern", pattern=r"^[0-9]{4}-[0-9]{2}$"),
            "2024 - 05",
            SlotValue("2024-05"),
        ),
        (
            SlotSpec(name="n", type="string", extract="pattern", pattern=r"^\d{3}\-\d{4}$"),
            "123 - 4567",
            SlotValue("123-4567"),
        ),
    ],
)
async def test_deterministic_extraction_converts_to_the_slot_type(
    slot: SlotSpec, text: str, expected: SlotValue
) -> None:
    assert await DeterministicSlotExtractor().extract(slot, turn(text)) == expected


async def test_extraction_reports_why_there_is_no_value() -> None:
    slot = SlotSpec(name="n", type="int")
    assert isinstance(await DeterministicSlotExtractor().extract(slot, turn("none")), NoSlotValue)
    assert isinstance(await DeterministicSlotExtractor().extract(slot, turn("")), NoSlotValue)
    digits = SlotSpec(name="n", type="string", extract="pattern", pattern=r"^[0-9]{3}$")
    spaced = await DeterministicSlotExtractor().extract(digits, turn("1 2 3 4"))
    assert isinstance(spaced, NoSlotValue)


@pytest.mark.parametrize(
    ("pattern", "text"),
    [(r"^\d+$", "1500.50"), (r"^[0-9]{1,3}$", "1.5"), (r"^[0-9]{3}$", "12.5 ")],
)
async def test_a_decimal_point_is_never_removed_as_a_separator(pattern: str, text: str) -> None:
    """A dot between two digits is a decimal point: removing it would save another number."""
    slot = SlotSpec(name="n", type="int", extract="pattern", pattern=pattern)
    assert isinstance(await DeterministicSlotExtractor().extract(slot, turn(text)), NoSlotValue)


def test_yes_no_needs_a_clear_answer() -> None:
    assert read_yes_no(turn("Yes, go ahead")) == "yes"
    assert read_yes_no(turn("nahi")) == "no"
    assert read_yes_no(turn("yes no")) is None
    assert read_yes_no(turn(button="no")) == "no"


def test_choice_by_button_id_label_or_number() -> None:
    options = [ChoiceOption(id="a", label="Alpha"), ChoiceOption(id="b", label="Beta")]
    assert read_choice(turn(button="b"), options) == "b"
    assert read_choice(turn(button="zzz"), options) is None
    assert read_choice(turn("alpha"), options) == "a"
    assert read_choice(turn("2"), options) == "b"
    assert read_choice(turn("3"), options) is None
