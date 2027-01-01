"""Pure checks: an expectation against what the orchestrator did.

Each returns the mismatches as sentences; an empty list is a pass. Nothing here reads the
engine: the inputs are the port's neutral observation and end state.
"""

from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from simulator.evals.port import EndState, ObjectivesView, RunView, ToolCallView, TurnObservation
from simulator.evals.spec import AskedSpec, EndSpec, ExpectSpec, LineSpec, ObjectivesSpec

NONE = "none"


def check_turn(
    expect: ExpectSpec, seen: TurnObservation, previous: TurnObservation | None = None
) -> list[str]:
    """`previous`: the observation of the message before `seen` (for `reply_differs`)."""
    problems: list[str] = []
    if expect.routing is not None and seen.routing not in expect.routing:
        wanted = " or ".join(expect.routing)
        problems.append(f"routing {seen.routing} ({seen.raw}), expected {wanted}")
    if expect.routing_not is not None and seen.routing in expect.routing_not:
        problems.append(f"routing {seen.routing} ({seen.raw}) is excluded")
    if expect.went_to is not None and seen.went_to != expect.went_to:
        problems.append(f"went to {seen.went_to}, expected {expect.went_to}")
    if expect.started is not None and sorted(seen.started) != sorted(expect.started):
        problems.append(f"started {list(seen.started)}, expected {list(expect.started)}")
    if expect.asked is not None:
        problems.extend(_asked(expect.asked, seen))
    if (
        expect.asked_not is not None
        and seen.asked is not None
        and not _asked(expect.asked_not, seen)
    ):
        problems.append(f"asked {seen.asked.graph}.{seen.asked.node}, which is excluded")
    sent = "\n".join(seen.replies).casefold()
    for text in expect.says or ():
        if text.casefold() not in sent:
            problems.append(f"reply does not say {text!r}")
    for text in expect.never_says or ():
        if text.casefold() in sent:
            problems.append(f"reply says {text!r}")
    if expect.replies_max is not None and len(seen.replies) > expect.replies_max:
        problems.append(f"{len(seen.replies)} messages sent, at most {expect.replies_max}")
    if expect.model_calls_max is not None and seen.model_calls > expect.model_calls_max:
        problems.append(f"{seen.model_calls} model calls, at most {expect.model_calls_max}")
    if expect.acknowledged is not None and seen.acknowledged != expect.acknowledged:
        problems.append(f"acknowledged {seen.acknowledged}, expected {expect.acknowledged}")
    if expect.language is not None and not same_language(seen.language, expect.language):
        problems.append(f"language {seen.language}, expected {expect.language}")
    if expect.objectives is not None:
        problems.extend(_objectives(expect.objectives, seen.objectives))
    if expect.reply_differs is not None:
        same = previous is not None and previous.replies == seen.replies
        if expect.reply_differs and same:
            problems.append("the reply repeats the previous reply word for word")
        if not expect.reply_differs and not same:
            problems.append("the reply differs from the previous reply")
    problems.extend(_lines(expect, seen))
    problems.extend(_sent(expect, seen))
    if expect.question_last is not None and seen.question_last is not expect.question_last:
        if seen.question_last is None:
            problems.append("no question pending, expected one as the last message")
        elif expect.question_last:
            problems.append(f"a message follows the pending question (sent {list(seen.sent)})")
        else:
            problems.append("the pending question is the last message")
    if expect.menu is not None and seen.menu != expect.menu:
        problems.append("a menu was shown" if seen.menu else "no menu was shown, expected one")
    return problems


def _sent(expect: ExpectSpec, seen: TurnObservation) -> list[str]:
    problems = [
        f"no message from response {response!r} (sent {list(seen.sent)})"
        for response in expect.sent or ()
        if response not in seen.sent
    ]
    problems += [
        f"a message from response {response!r} was sent"
        for response in expect.not_sent or ()
        if response in seen.sent
    ]
    return problems


def _lines(expect: ExpectSpec, seen: TurnObservation) -> list[str]:
    """Line records are read defensively: a key the engine does not record yet fails the
    entry that asks for it, with the records shown, never an error."""
    problems: list[str] = []
    shown = [_line_label(record) for record in seen.lines]
    for wanted in expect.lines or ():
        if not any(_line_matches(wanted, record) for record in seen.lines):
            problems.append(f"no line {_spec_label(wanted)} (lines: {shown})")
    for unwanted in expect.lines_not or ():
        if any(_line_matches(unwanted, record) for record in seen.lines):
            problems.append(f"a line {_spec_label(unwanted)} was said (lines: {shown})")
    return problems


def _line_matches(wanted: LineSpec, record: Mapping[str, JsonValue]) -> bool:
    if record.get("kind") != wanted.kind:
        return False
    if wanted.source is not None and record.get("source") != wanted.source:
        return False
    if wanted.about is not None and record.get("graph") != wanted.about:
        return False
    if wanted.also is not None:
        also = record.get("also")
        named = set(also) if isinstance(also, list) else set()
        if not set(wanted.also) <= named:
            return False
    return wanted.more is None or (record.get("more") is True) == wanted.more


def _spec_label(spec: LineSpec) -> str:
    parts = [spec.kind]
    if spec.source is not None:
        parts.append(f"source {spec.source}")
    if spec.about is not None:
        parts.append(f"about {spec.about}")
    if spec.also is not None:
        parts.append(f"also {list(spec.also)}")
    if spec.more is not None:
        parts.append(f"more {spec.more}")
    return ", ".join(parts)


def _line_label(record: Mapping[str, JsonValue]) -> str:
    label = f"{record.get('kind')}/{record.get('source')}"
    for key in ("graph", "also", "more"):
        if record.get(key) not in (None, "", [], False):
            label += f" {key}={record.get(key)}"
    return label


_MIXED = {"hinglish": "hi", "banglish": "bn"}
"""Names a model may give a mixed language, mapped to the language the customer mixes in."""


def same_language(seen: str | None, wanted: str) -> bool:
    """`hi` matches `hi`, `hi-IN`, `hi-en`, `hi_en` and `hinglish`; case is ignored."""
    if seen is None:
        return False
    return _primary(seen) == _primary(wanted)


def _primary(language: str) -> str:
    primary = language.replace("_", "-").split("-", 1)[0].casefold()
    return _MIXED.get(primary, primary)


def _asked(expect: AskedSpec | str, seen: TurnObservation) -> list[str]:
    asked = seen.asked
    if expect == NONE:
        return [] if asked is None else [f"asked {asked.graph}.{asked.node}, expected nothing"]
    assert isinstance(expect, AskedSpec)
    if asked is None:
        return ["no question pending, expected one"]
    problems = []
    if expect.graph is not None and asked.graph != expect.graph:
        problems.append(f"question from {asked.graph}, expected {expect.graph}")
    if expect.node is not None and asked.node != expect.node:
        problems.append(f"question {asked.graph}.{asked.node}, expected node {expect.node}")
    if expect.has_options is not None and bool(asked.options) != expect.has_options:
        problems.append(f"question options {list(asked.options)}, has_options {expect.has_options}")
    if expect.keep_or_change is not None and asked.keep_or_change != expect.keep_or_change:
        problems.append(
            f"question {asked.graph}.{asked.node} "
            + ("offers a value given before" if asked.keep_or_change else "is not a keep-or-change")
        )
    return problems


def _objectives(expect: ObjectivesSpec, seen: ObjectivesView) -> list[str]:
    problems = []
    if expect.active is not None:
        wanted = None if expect.active == NONE else expect.active
        if seen.active != wanted:
            problems.append(f"active objective {seen.active}, expected {wanted}")
    if expect.paused is not None and sorted(seen.paused) != sorted(expect.paused):
        problems.append(f"paused {list(seen.paused)}, expected {list(expect.paused)}")
    if expect.queued is not None and tuple(seen.queued) != tuple(expect.queued):
        problems.append(f"queued {list(seen.queued)}, expected {list(expect.queued)}")
    if expect.background is not None:
        wanted = None if expect.background == NONE else expect.background
        if seen.background != wanted:
            problems.append(f"background objective {seen.background}, expected {wanted}")
    for graph, details in (expect.details or {}).items():
        recorded = seen.details.get(graph, {})
        for key, value in details.items():
            if not _matches(recorded.get(key), value):
                problems.append(
                    f"details of {graph}: {key}={recorded.get(key)!r}, expected {value!r}"
                )
    return problems


def check_end(expect: EndSpec, end: EndState) -> list[str]:
    problems: list[str] = []
    for graph, count in (expect.runs or {}).items():
        made = sum(run.graph == graph for run in end.runs)
        if made != count:
            problems.append(f"{made} runs of {graph}, expected {count}")
    for graph, state in (expect.ended or {}).items():
        last = _last(end.runs, graph)
        if last is None:
            problems.append(f"no run of {graph}, expected one that ended {state}")
        elif state not in (last.status, last.outcome):
            problems.append(f"last {graph} run is {last.status}/{last.outcome}, expected {state}")
    for operation, count in (expect.calls or {}).items():
        made = end.operation_calls.get(operation, 0)
        if made != count:
            problems.append(f"{operation} called {made} times, expected {count}")
    for operation, count in (expect.tool_calls or {}).items():
        made = sum(call.operation == operation for call in end.tool_calls)
        if made != count:
            problems.append(f"tool {operation} called {made} times, expected {count}")
    for operation, values in (expect.tool_args or {}).items():
        if not any(_has_args(call, operation, values) for call in end.tool_calls):
            seen = [dict(c.request) for c in end.tool_calls if c.operation == operation]
            problems.append(f"no {operation} call with {values!r} (calls: {seen!r})"[:300])
    for operation, values in (expect.tool_args_not or {}).items():
        if any(_has_args(call, operation, values) for call in end.tool_calls):
            problems.append(f"a {operation} call has {values!r}, which is excluded")
    for graph, values in (expect.ctx or {}).items():
        last = _last(end.runs, graph)
        if last is None:
            problems.append(f"no run of {graph} to read ctx from")
            continue
        for slot, value in values.items():
            if not _matches(last.ctx.get(slot), value):
                problems.append(f"{graph} ctx.{slot}={last.ctx.get(slot)!r}, expected {value!r}")
    return problems


def _has_args(call: ToolCallView, operation: str, values: Mapping[str, JsonValue]) -> bool:
    return call.operation == operation and all(
        _matches(call.request.get(key), value) for key, value in values.items()
    )


def check_same(
    fields: Sequence[str], seen: Sequence[tuple[str, Sequence[TurnObservation]]]
) -> list[str]:
    """Every variant's observation at each expect step agrees on `fields`."""
    problems: list[str] = []
    if len(seen) < 2:
        return problems
    for step in range(min(len(observations) for _, observations in seen)):
        for name in fields:
            values = {variant: _field(obs[step], name) for variant, obs in seen}
            if len(set(values.values())) > 1:
                shown = "; ".join(f"{v!r}: {value}" for v, value in values.items())
                problems.append(f"expect {step + 1}: {name} differs across variants ({shown})")
    return problems


def _field(seen: TurnObservation, name: str) -> str:
    if name == "routing":
        return seen.routing.value
    if name == "started":
        return ",".join(sorted(seen.started)) or "-"
    if name == "went_to":
        return seen.went_to or "-"
    return "-" if seen.asked is None else f"{seen.asked.graph}.{seen.asked.node}"


def _last(runs: tuple[RunView, ...], graph: str) -> RunView | None:
    return next((run for run in reversed(runs) if run.graph == graph), None)


ANY = "*"
"""A wanted value that matches any non-empty value."""
CONTAINS = "~"
"""Prefix of a wanted text that matches when the value contains the rest (case ignored)."""


def _matches(seen: JsonValue | None, wanted: JsonValue) -> bool:
    """Equal, comparing text without case and surrounding space, and numbers as numbers;
    `*` matches any non-empty value and `~text` any value containing `text`."""
    if wanted == ANY:
        return seen not in (None, "", [], {})
    if isinstance(wanted, str) and wanted.startswith(CONTAINS):
        return wanted[1:].strip().casefold() in str(seen if seen is not None else "").casefold()
    if isinstance(wanted, str) and isinstance(seen, str):
        return seen.strip().casefold() == wanted.strip().casefold()
    if isinstance(wanted, int | float) and isinstance(seen, int | float | str):
        try:
            return float(seen) == float(wanted)
        except ValueError:
            return False
    if isinstance(wanted, Mapping) and isinstance(seen, Mapping):
        return all(_matches(seen.get(k), v) for k, v in wanted.items())
    return seen == wanted
