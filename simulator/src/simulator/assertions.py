"""Pure evaluators for `expect` and `assert` (graph-format §12).

Each returns the list of mismatches (empty = passed). Text checks are case- and
whitespace-insensitive substring matches, because reply wording from `LLM_PHRASED` responses
may vary while amounts, dates, IDs, and statuses may not (poc-01 §2.3).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from pydantic import JsonValue

from simulator.observation import FinalObservation, TurnObservation
from simulator.probe import BindingRecord, Missing, PromptExpiry, Reply
from simulator.spec import AssertSpec, BindingExpect, ExpectSpec


@dataclass(frozen=True, slots=True)
class Mismatch:
    """One failed check: which check, what the scenario expected, what the world showed."""

    check: str
    expected: str
    actual: str
    actual_value: JsonValue | Missing = Missing.MISSING
    expected_value: JsonValue | Missing = Missing.MISSING
    observed_items: tuple[str, ...] = ()
    expected_items: tuple[str, ...] = ()
    prompt_expiry: PromptExpiry | None = None

    def render(self) -> str:
        return f"{self.check}: expected {self.expected}, got {self.actual}"


def check_expectation(spec: ExpectSpec, seen: TurnObservation) -> list[Mismatch]:
    mismatches: list[Mismatch] = []
    prefix = f"{spec.root}." if spec.root else ""
    if spec.cursor is not None and seen.cursor != spec.cursor:
        mismatches.append(
            Mismatch(f"{prefix}cursor", spec.cursor, _text(seen.cursor), _available(seen.cursor))
        )
    if spec.status is not None and seen.status != spec.status:
        mismatches.append(
            Mismatch(
                f"{prefix}status",
                spec.status.value,
                _text(seen.status),
                _available(seen.status.value if seen.status else None),
            )
        )
    if spec.last_edge is not None and seen.last_edge != spec.last_edge:
        expiry = seen.last_edge if isinstance(seen.last_edge, PromptExpiry) else None
        label = seen.last_edge if isinstance(seen.last_edge, str) else None
        mismatches.append(
            Mismatch(
                f"{prefix}last_edge",
                spec.last_edge,
                "prompt expired" if expiry else _text(label),
                _available(label),
                prompt_expiry=expiry,
            )
        )
    mismatches.extend(_check_says(spec.says, spec.never_says, seen.replies))
    for path, expected in spec.ctx.items():
        actual = seen.ctx.get(path, Missing.MISSING)
        if not same_value(expected, actual):
            mismatches.append(
                Mismatch(
                    f"{prefix}ctx.{path}", repr(expected), _value_text(actual), actual, expected
                )
            )
    if spec.binding is not None:
        mismatches.extend(_check_binding(spec.binding, seen.binding))
    return mismatches


def check_assertion(spec: AssertSpec, seen: FinalObservation) -> list[Mismatch]:
    mismatches: list[Mismatch] = []
    if spec.outcome is not None and seen.outcome != spec.outcome:
        mismatches.append(
            Mismatch("outcome", spec.outcome, _text(seen.outcome), _available(seen.outcome))
        )
    for root, expected in spec.outcomes.items():
        root_outcome = seen.outcomes.get(root)
        if root_outcome != expected:
            mismatches.append(
                Mismatch(
                    f"outcomes.{root}", expected, _text(root_outcome), _available(root_outcome)
                )
            )
    if spec.visited and not _visited_in_order(spec.visited, seen.visits):
        mismatches.append(
            Mismatch(
                "visited",
                f"{spec.visited} in order",
                f"visits {list(seen.visits)}",
                observed_items=tuple(seen.visits),
                expected_items=tuple(spec.visited),
            )
        )
    for node, count in spec.visit_count.items():
        actual = sum(1 for visit in seen.visits if node_matches(node, visit))
        if actual != count:
            mismatches.append(Mismatch(f"visit_count.{node}", str(count), str(actual), actual))
    for operation, count in spec.tool_calls.items():
        actual = sum(1 for call in seen.tool_calls if call.operation == operation)
        if actual != count:
            mismatches.append(Mismatch(f"tool_calls.{operation}", str(count), str(actual), actual))
    for policy, rule in spec.decisions.items():
        latest = next((d for d in reversed(seen.decisions) if d.policy == policy), None)
        matched_rule = latest.rule if latest is not None else None
        observed_rule = None if latest is None else matched_rule or "UNKNOWN"
        if observed_rule != rule:
            actual_rule = matched_rule or (
                "no rule matched" if latest is not None else "no decision"
            )
            mismatches.append(
                Mismatch(f"decisions.{policy}", rule, actual_rule, _available(matched_rule))
            )
    for kind, count in spec.created.items():
        actual = seen.created.get(kind, 0)
        if actual != count:
            mismatches.append(Mismatch(f"created.{kind}", str(count), str(actual), actual))
    return mismatches


def node_matches(name: str, visit: str) -> bool:
    """`create_order` matches a visit to that node in any frame; `a/b` matches the frame-path
    suffix `a/b`. Frame paths come from `SimulationProbe.visits`."""
    return visit == name or visit.endswith("/" + name)


def same_value(expected: JsonValue, actual: JsonValue | Missing) -> bool:
    """Equality, with numbers compared by value so `1240` matches `"1240.00"` (decimals are
    JSON strings)."""
    if isinstance(actual, Missing):
        return False
    if expected == actual and type(expected) is type(actual):
        return True
    left, right = _as_decimal(expected), _as_decimal(actual)
    return left is not None and right is not None and left == right


def normalise(text: str) -> str:
    return " ".join(text.split()).casefold()


def _check_says(
    says: Sequence[str], never_says: Sequence[str], replies: Sequence[Reply]
) -> list[Mismatch]:
    texts = [normalise(reply.text) for reply in replies]
    shown = _replies_text(replies)
    mismatches = [
        Mismatch(
            "says",
            repr(wanted),
            f"replies {shown}" if replies else "no reply",
            observed_items=tuple(reply.text for reply in replies),
        )
        for wanted in says
        if not any(normalise(wanted) in text for text in texts)
    ]
    mismatches.extend(
        Mismatch(
            "never_says",
            f"no {forbidden!r}",
            f"replies {shown}",
            observed_items=tuple(
                reply.text for reply in replies if normalise(forbidden) in normalise(reply.text)
            ),
        )
        for forbidden in never_says
        if any(normalise(forbidden) in text for text in texts)
    )
    return mismatches


def _check_binding(expected: BindingExpect, seen: BindingRecord | None) -> list[Mismatch]:
    wanted = _binding_text(expected.act, expected.target)
    if seen is None:
        return [Mismatch("binding", wanted, "none")]
    act_ok = seen.act == expected.act
    target_ok = expected.target is None or seen.target == expected.target
    if act_ok and target_ok:
        return []
    return [Mismatch("binding", wanted, _binding_text(seen.act, seen.target))]


def _visited_in_order(expected: Sequence[str], visits: Sequence[str]) -> bool:
    remaining = iter(visits)
    return all(any(node_matches(name, visit) for visit in remaining) for name in expected)


def _as_decimal(value: JsonValue) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _binding_text(act: str, target: str | None) -> str:
    return f"{act} → {target}" if target else act


def _replies_text(replies: Sequence[Reply]) -> str:
    return "[" + " | ".join(reply.text for reply in replies) + "]" if replies else "none"


def _text(value: object) -> str:
    return "none" if value is None else str(value)


def _available(value: str | None) -> str | Missing:
    return Missing.MISSING if value is None else value


def _value_text(value: JsonValue | Missing) -> str:
    return "not set" if isinstance(value, Missing) else repr(value)
