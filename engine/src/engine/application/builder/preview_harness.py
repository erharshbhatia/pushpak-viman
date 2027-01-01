"""The harness root for a subgraph preview and for a standalone subgraph
scenario in a check.

A subgraph has no intents (V013), so a customer cannot be routed to it. A preview or a
standalone scenario of one runs through a generated root graph, `preview_harness@1`, that
exists only in that world:
- one intent, `PREVIEW_SUBGRAPH`, with a menu button, so the `start` control reaches it in
  Layer 1;
- `run`: a `SUBGRAPH` node pinning the target at its world version, with `input` built from
  literal values the author gives for the target's `interface.inputs` (graph constants, never
  facts), checked against their declared types;
- one `RESPOND` per `interface.outcome`, naming the outcome and showing the outputs (scalars
  by value, structured ones as "returned");
- one `COMPLETE` per outcome, ending the harness with the subgraph's own outcome (what a
  scenario's `assert.outcome` reads).

The document is generic: it holds no tenant words, only what the target's own interface says.
The caller validates it with the file validator before any world is built.
"""

import json
import math
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from engine.application.builder.results import RefusalCode, Refused
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.spec.common import FieldSpec, is_duration_literal
from engine.graph.spec.graph import GraphSpec
from engine.runtime.graphs import spec_document

HARNESS_ID = "preview_harness"
HARNESS_VERSION = 1
HARNESS_INTENT = "PREVIEW_SUBGRAPH"
HARNESS_BUTTON = "menu.preview_subgraph"
HARNESS_EXPIRED = "HARNESS_EXPIRED"
"""The harness's own expiry outcome: never one a subgraph declares, so `assert.outcome` and
the preview trace tell a question expiring in the harness from the subgraph's outcomes."""
SCALAR_TYPES = frozenset({"string", "int", "decimal", "bool", "datetime", "date", "duration"})
_ENUM = re.compile(r"^enum\[(?P<values>[^\]]*)\]$")
_LIST = re.compile(r"^list<(?P<item>.+)>$")
_MAP = re.compile(r"^map<\s*string\s*,\s*(?P<item>.+)>$")


def harness_ref() -> GraphRef:
    return GraphRef(HARNESS_ID, HARNESS_VERSION)


def harness_document(
    target: GraphSpec, installed: GraphRef, inputs: Mapping[str, JsonValue]
) -> dict[str, JsonValue] | Refused:
    """The harness root that runs `target` (installed in the world as `installed`) with
    `inputs`, or why the inputs do not fit the target's interface (`NOT_PREVIEWABLE`)."""
    interface = target.interface
    declared = interface.inputs if interface is not None else {}
    literals = input_literals(declared, inputs)
    if isinstance(literals, Refused):
        return literals
    outputs = interface.outputs if interface is not None else {}
    outcomes = list(interface.outcomes) if interface is not None else []
    return {
        "graph": {
            "id": HARNESS_ID,
            "version": HARNESS_VERSION,
            "kind": "ROOT",
            "title": f"Preview of {installed}",
            "description": "Runs one subgraph for a builder preview (generated, world-local)",
            "owner": "builder-preview",
            "connectors": list(target.graph.connectors),
        },
        "intents": [
            {
                "id": HARNESS_INTENT,
                "description": f"Run {installed} for a preview",
                "examples": {"en": [f"preview {installed.id}"]},
                "buttons": [HARNESS_BUTTON],
            }
        ],
        "types": spec_document(target).get("types") or {},
        "context": {
            name: {"type": field.type, "source": "COMPUTED"} for name, field in outputs.items()
        },
        "entry": "run",
        "defaults": {"prompt_ttl": "24h", "on_prompt_expired": "expired"},
        "nodes": {
            "run": {
                "type": "SUBGRAPH",
                "graph": str(installed),
                "input": literals,
                "save_as": "ctx",
                "edges": {outcome: f"said_{outcome.lower()}" for outcome in outcomes},
            },
            **{
                f"said_{outcome.lower()}": {
                    "type": "RESPOND",
                    "message": f"outcome_{outcome.lower()}",
                    "edges": {"next": f"done_{outcome.lower()}"},
                }
                for outcome in outcomes
            },
            **{
                f"done_{outcome.lower()}": {"type": "COMPLETE", "outcome": outcome}
                for outcome in outcomes
            },
            "expired": {"type": "COMPLETE", "outcome": HARNESS_EXPIRED},
        },
        "responses": {
            f"outcome_{outcome.lower()}": {
                "mode": "TEMPLATE",
                "text": {"en": {"default": outcome_text(installed, outcome, outputs)}},
            }
            for outcome in outcomes
        },
    }


def outcome_text(installed: GraphRef, outcome: str, outputs: Mapping[str, FieldSpec]) -> str:
    """`Preview: <ref> finished with outcome X.` plus one line per output that was set."""
    parts = [f"Preview: {installed} finished with outcome {outcome}."]
    for name, field in sorted(outputs.items()):
        shown = f"{{{{ ctx.{name} }}}}" if _is_scalar(field.type) else "returned"
        parts.append(f"{{% if ctx.{name} is defined %}} {name}: {shown}.{{% endif %}}")
    return "".join(parts)


def input_literals(
    declared: Mapping[str, FieldSpec], given: Mapping[str, JsonValue]
) -> dict[str, JsonValue] | Refused:
    """CEL literals for the `SUBGRAPH` node's `input`, or which input is missing, unknown or
    of the wrong type."""
    unknown = sorted(set(given) - set(declared))
    if unknown:
        return _refused(f"the subgraph has no input {', '.join(unknown)}")
    literals: dict[str, JsonValue] = {}
    for name, field in declared.items():
        if name not in given or given[name] is None:
            if field.required:
                return _refused(f"the subgraph needs the input {name!r} ({field.type})")
            continue
        literal = cel_literal(field.type, given[name])
        if literal is None:
            return _refused(f"input {name!r} must be a {field.type}, got {given[name]!r}")
        literals[name] = literal
    return literals


def cel_literal(type_name: str, value: JsonValue) -> str | None:
    """`value` as a CEL literal of `type_name`, or None when it is not one."""
    enum = _ENUM.match(type_name)
    if enum is not None:
        allowed = {v.strip() for v in enum.group("values").split(",")}
        return _string(value) if isinstance(value, str) and value in allowed else None
    listed = _LIST.match(type_name)
    if listed is not None:
        if not isinstance(value, list):
            return None
        items = [cel_literal(listed.group("item").strip(), item) for item in value]
        return None if any(i is None for i in items) else f"[{', '.join(map(str, items))}]"
    mapped = _MAP.match(type_name)
    if mapped is not None:
        if not isinstance(value, dict):
            return None
        entries = {k: cel_literal(mapped.group("item").strip(), v) for k, v in value.items()}
        if any(v is None for v in entries.values()):
            return None
        return "{" + ", ".join(f"{_string(k)}: {v}" for k, v in entries.items()) + "}"
    return _scalar(type_name, value)


def _scalar(type_name: str, value: JsonValue) -> str | None:
    match type_name:
        case "string" | "datetime" | "date":
            return _string(value) if isinstance(value, str) else None
        case "duration":
            return _string(value) if isinstance(value, str) and is_duration_literal(value) else None
        case "bool":
            return ("true" if value else "false") if isinstance(value, bool) else None
        case "int":
            return str(value) if isinstance(value, int) and not isinstance(value, bool) else None
        case "decimal":
            return _decimal(value)
        case _:
            # A structured type (a connector or local type): a map literal of JSON values.
            return _json(value) if isinstance(value, dict) and _finite(value) else None


def _decimal(value: JsonValue) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return format(number, "f") if number.is_finite() else None


def _json(value: JsonValue) -> str:
    """A JSON value as CEL: strings quoted, numbers and booleans as such, maps and lists."""
    match value:
        case dict():
            body = ", ".join(f"{_string(k)}: {_json(v)}" for k, v in value.items())
            return f"{{{body}}}"
        case list():
            return f"[{', '.join(_json(v) for v in value)}]"
        case bool():
            return "true" if value else "false"
        case None:
            return "null"
        case str():
            return _string(value)
        case _:
            return str(value)


def _finite(value: JsonValue) -> bool:
    """No NaN or infinity anywhere in `value` (they have no CEL literal)."""
    match value:
        case dict():
            return all(_finite(v) for v in value.values())
        case list():
            return all(_finite(v) for v in value)
        case float():
            return math.isfinite(value)
        case _:
            return True


def _string(text: str) -> str:
    """A double-quoted CEL string (JSON escaping is valid CEL escaping)."""
    return json.dumps(text, ensure_ascii=False)


def _is_scalar(type_name: str) -> bool:
    return type_name in SCALAR_TYPES or _ENUM.match(type_name) is not None


def _refused(reason: str) -> Refused:
    return Refused(reason, RefusalCode.NOT_PREVIEWABLE)
