"""What each visit of a traversal received and produced, from the stored visit log.

`node_visit.result` holds a visit's `writes`, `output`, `messages` and `audit`. A visit's input
is not stored: it is its frame's `ctx` at entry, rebuilt here by folding the writes of the
frame's earlier visits. Nothing new is recorded, so the runtime and the schema are untouched.

Two things the log does not hold, so the input can lack them:

- a root frame's starting `ctx` (`start_traversal` inputs). A slot no visit writes still has its
  starting value in the traversal's own frame, so it is taken from there; a starting value that
  was overwritten later is gone;
- a subgraph frame's `inputs` (they live on the frame, which is popped when it completes).

Values are shown as stored (no extra redaction) and cut for size.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from engine.domain.traversal import Traversal
from engine.domain.values import TAG, JsonValue, encode_value
from engine.domain.visit import NodeVisit, VisitStatus

MAX_VALUE_CHARS = 4096
"""A value larger than this (as JSON) is replaced by a marked cut (`cut`)."""
MAX_INPUT_CHARS = 32_768
"""A visit's whole input; past it, the slots that did not fit are named, not shown."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VisitValues:
    input: dict[str, JsonValue]
    """The frame's `ctx` at entry, by slot."""
    output: JsonValue
    writes: dict[str, JsonValue]
    audit: dict[str, JsonValue]
    messages_sent: int


def visit_values(
    visits: Iterable[NodeVisit], traversal: Traversal | None = None
) -> dict[int, VisitValues]:
    """The values of each visit, by `visit_seq`. `traversal` supplies the root's starting `ctx`."""
    ordered = sorted(visits, key=lambda visit: visit.visit_seq)
    # One `ctx` per open frame: a deeper visit opens a frame, a shallower one closes those above.
    frames: list[dict[str, JsonValue]] = []
    values: dict[int, VisitValues] = {}
    for visit in ordered:
        del frames[visit.frame_depth + 1 :]
        while len(frames) <= visit.frame_depth:
            frames.append({} if frames else _starting_ctx(ordered, traversal))
        ctx = frames[visit.frame_depth]
        writes = _mapping(visit.result.get("writes"))
        values[visit.visit_seq] = _values(visit, ctx, writes)
        if visit.status is VisitStatus.COMPLETED:
            for path, value in writes.items():
                _apply(ctx, path, value)
    return values


def shown(value: JsonValue) -> JsonValue:
    """A stored value as a person reads it, cut for size."""
    return _cut(_plain(value))


def shown_mapping(values: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    return {key: shown(value) for key, value in values.items()}


def _values(
    visit: NodeVisit, ctx: Mapping[str, JsonValue], writes: Mapping[str, JsonValue]
) -> VisitValues:
    messages = visit.result.get("messages")
    return VisitValues(
        input=_fitted(shown_mapping(ctx)),
        output=shown(visit.result.get("output")),
        writes=shown_mapping(writes),
        audit=shown_mapping(_mapping(visit.result.get("audit"))),
        messages_sent=len(messages) if isinstance(messages, list) else 0,
    )


def _starting_ctx(visits: Iterable[NodeVisit], traversal: Traversal | None) -> dict[str, JsonValue]:
    """The root slots no root visit writes: they still hold what the traversal started with."""
    if traversal is None or not traversal.frames:
        return {}
    written = {
        path.split(".")[1]
        for visit in visits
        if visit.frame_depth == 0
        for path in _mapping(visit.result.get("writes"))
    }
    return {
        slot: encode_value(fact.value)
        for slot, fact in traversal.frames[0].ctx.items()
        if slot not in written
    }


def _apply(ctx: dict[str, JsonValue], path: str, value: JsonValue) -> None:
    """One stored write on the encoded `ctx`, as `runtime.frames.apply_writes` does it."""
    slot, *keys = path.split(".")[1:]
    if not keys:
        if value is None:
            ctx.pop(slot, None)
        else:
            ctx[slot] = value
    elif value is not None or slot in ctx:
        ctx[slot] = _set_nested(ctx.get(slot), keys, value)


def _set_nested(base: JsonValue, keys: list[str], value: JsonValue) -> JsonValue:
    mapping = dict(base) if isinstance(base, dict) and TAG not in base else {}
    head, rest = keys[0], keys[1:]
    if rest:
        mapping[head] = _set_nested(mapping.get(head), rest, value)
    elif value is None:
        mapping.pop(head, None)
    else:
        mapping[head] = value
    return mapping


def _plain(value: JsonValue) -> JsonValue:
    """Tagged values (`domain.values`) as plain JSON: decimals and times become text."""
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if not isinstance(value, dict):
        return value
    payload = value.get("v")
    match value.get(TAG):
        case "map" if isinstance(payload, dict):
            return {key: _plain(item) for key, item in payload.items()}
        case "decimal" | "datetime":
            return payload
        case "duration":
            return f"{payload}s"
        case "unknown":
            return "UNKNOWN"
    return {key: _plain(item) for key, item in value.items()}


def _cut(value: JsonValue) -> JsonValue:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= MAX_VALUE_CHARS:
        return value
    return {"cut": True, "size": len(text), "start": text[:MAX_VALUE_CHARS]}


def _fitted(values: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """`values` up to `MAX_INPUT_CHARS`; a slot past it keeps its name and size."""
    left = MAX_INPUT_CHARS
    fitted: dict[str, JsonValue] = {}
    for key, value in values.items():
        size = len(json.dumps(value, ensure_ascii=False))
        left -= size
        fitted[key] = value if left >= 0 else {"cut": True, "size": size, "start": ""}
    return fitted


def _mapping(raw: JsonValue) -> Mapping[str, JsonValue]:
    return raw if isinstance(raw, dict) else {}
