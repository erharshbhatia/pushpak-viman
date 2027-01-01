"""`DeterministicSlotExtractor`: the default `SlotExtractor` (no model).

`pattern` searches the slot's regular expression (the whole match, or the named group
`value` if the pattern has one); when the text as written does not match, the text with its
spacing, dots, dashes and slashes removed must match the whole pattern (a value as the
customer wrote it: "900 000 0002"). A dash, dot or slash the pattern itself uses as
a literal character is kept, and a dot between two digits is never removed (a decimal point:
"1500.50" must not become 150050); `none` takes the whole text; `auto` uses the pattern if
there is one, else the whole text; `model` behaves like `auto` here (the model step is
`ModelAssistedSlotExtractor`). The candidate is then converted to the slot type
(`string`, `int`, `decimal`, `bool`, `enum[...]`; other types stay text).
"""

import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from engine.domain.turn import Turn
from engine.expr.unknown import Value
from engine.graph.spec.nodes.collect import SlotSpec
from engine.nodes.answers import NO, YES, read_yes_no_text
from engine.nodes.ports import NoSlotValue, SlotExtraction, SlotValue, StructuredModels

_INT = re.compile(r"-?\d+")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_ENUM = re.compile(r"^enum\[(.*)\]$")
_SEPARABLE = "-./"
"""Characters removed as separators unless the pattern uses them literally (spaces always)."""


class DeterministicSlotExtractor:
    async def extract(
        self, slot: SlotSpec, turn: Turn, *, models: StructuredModels | None = None
    ) -> SlotExtraction:
        return extract_deterministic(slot, turn)


def extract_deterministic(slot: SlotSpec, turn: Turn) -> SlotExtraction:
    """The deterministic extraction (no model): pattern or whole text, then type conversion."""
    return _from_text(slot, turn.text or turn.button or "")


def typed_value(slot: SlotSpec, text: str) -> Value:
    """The value `slot` takes from `text` exactly as from a typed answer (trimmed, `pattern`
    with the separator rule, type conversion), or None when a typed answer would be refused.
    A carried value is checked this way."""
    extracted = _from_text(slot, text)
    return extracted.value if isinstance(extracted, SlotValue) else None


def _from_text(slot: SlotSpec, text: str) -> SlotExtraction:
    text = text.strip()
    if not text:
        return NoSlotValue("empty answer")
    candidate = slot_candidate(slot, text)
    if candidate is None:
        return NoSlotValue("the answer does not match the slot pattern")
    value = _convert(slot.type, candidate)
    if value is None:
        return NoSlotValue(f"the answer is not a valid {slot.type}")
    return SlotValue(value)


def slot_candidate(slot: SlotSpec, text: str) -> str | None:
    """The part of `text` the slot takes: its `pattern`'s match (as written, else with
    separators removed), or the whole text when the slot has no pattern or extracts `none`.
    None when the pattern does not match."""
    if slot.extract == "none" or slot.pattern is None:
        return text
    match = re.search(slot.pattern, text)
    if match is None:
        compact = _separators(slot.pattern).sub("", text)
        match = re.fullmatch(slot.pattern, compact) if compact != text else None
    if match is None:
        return None
    return match.group("value") if "value" in match.re.groupindex else match.group(0)


@lru_cache(maxsize=256)
def _separators(pattern: str) -> re.Pattern[str]:
    """What `slot_candidate` may remove from a value for `pattern`: whitespace, and each of
    `-`, `.`, `/` the pattern does not use literally; a dot only when it is not between two
    digits."""
    used = _literal_separators(pattern)
    removable = "".join(re.escape(c) for c in _SEPARABLE if c not in used and c != ".")
    alternatives = [rf"[\s{removable}]"]
    if "." not in used:
        alternatives.append(r"(?<!\d)\.|\.(?!\d)")
    return re.compile("|".join(alternatives))


def _literal_separators(pattern: str) -> set[str]:
    """The characters of `_SEPARABLE` that `pattern` matches literally: escaped anywhere; a
    bare `-` or `/` outside a character class; inside a class a `.` or `/`, or a `-` that is
    not a range (first, last, or escaped). An unescaped `.` outside a class is a wildcard."""
    used: set[str] = set()
    i, in_class, position = 0, False, 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            following = pattern[i + 1 : i + 2]
            if following and following in _SEPARABLE:
                used.add(following)
            i, position = i + 2, position + 1
            continue
        if not in_class:
            if char == "[":
                in_class, position = True, 0
                if pattern[i + 1 : i + 2] == "^":
                    i += 1
            elif char in "-/":
                used.add(char)
        elif char == "]" and position > 0:
            in_class = False
        elif char == "-":
            if position == 0 or pattern[i + 1 : i + 2] == "]":
                used.add(char)
            position += 1
        else:
            if char in "./":
                used.add(char)
            position += 1
        i += 1
    return used


def _convert(slot_type: str, text: str) -> Value:
    kind = slot_type.strip()
    if kind == "int":
        found = _INT.search(text)
        return int(found.group(0)) if found else None
    if kind == "decimal":
        found = _NUMBER.search(text)
        try:
            return Decimal(found.group(0)) if found else None
        except InvalidOperation:
            return None
    if kind == "bool":
        answer = read_yes_no_text(text)
        return {YES: True, NO: False}.get(answer) if answer else None
    enum = _ENUM.match(kind)
    if enum is not None:
        choices = [c.strip() for c in enum.group(1).split(",")]
        return next((c for c in choices if c.lower() == text.lower()), None)
    return text
