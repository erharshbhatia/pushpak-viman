"""JSON form of expression values (graph-format §3), for JSONB columns and audit records.

`Value` (from `engine.expr.unknown`) has types JSON lacks: `Decimal`, aware `datetime`,
`timedelta`, and the `UNKNOWN` marker. They are written as tagged objects
(`{"$t": "decimal", "v": "12.50"}`) so a round trip keeps the exact type; a map that happens to
contain the tag key is wrapped the same way, so no user data is ever misread as a tag.
"""

from datetime import datetime, timedelta
from decimal import Decimal

from engine.domain.errors import EngineError
from engine.expr.unknown import UNKNOWN, Unknown, Value

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None

TAG = "$t"


class ValueDecodeError(EngineError):
    """Stored JSON does not describe a value (corrupt or foreign data)."""


def encode_value(value: Value | Unknown) -> JsonValue:
    """A JSON-safe form of `value` that `decode_value` turns back into an equal value."""
    if isinstance(value, Unknown):
        return {TAG: "unknown"}
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return {TAG: "decimal", "v": str(value)}
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError("datetime values must be timezone-aware")
        return {TAG: "datetime", "v": value.isoformat()}
    if isinstance(value, timedelta):
        return {TAG: "duration", "v": value.total_seconds()}
    if isinstance(value, list):
        return [encode_value(item) for item in value]
    encoded = {key: encode_value(item) for key, item in value.items()}
    return {TAG: "map", "v": encoded} if TAG in value else encoded


def decode_value(data: JsonValue) -> Value | Unknown:
    """The value `encode_value` wrote."""
    if data is None or isinstance(data, bool | int | float | str):
        return data
    if isinstance(data, list):
        return [decode_value(item) for item in data]
    tag = data.get(TAG)
    if tag is None:
        return {key: decode_value(item) for key, item in data.items()}
    return _decode_tagged(str(tag), data.get("v"))


def _decode_tagged(tag: str, payload: JsonValue) -> Value | Unknown:
    if tag == "unknown":
        return UNKNOWN
    if tag == "decimal" and isinstance(payload, str):
        return Decimal(payload)
    if tag == "datetime" and isinstance(payload, str):
        return datetime.fromisoformat(payload)
    if tag == "duration" and isinstance(payload, int | float):
        return timedelta(seconds=payload)
    if tag == "map" and isinstance(payload, dict):
        return {key: decode_value(item) for key, item in payload.items()}
    raise ValueDecodeError(f"unknown value tag {tag!r}")


def encode_mapping(values: "dict[str, Value | Unknown]") -> dict[str, JsonValue]:
    return {key: encode_value(value) for key, value in values.items()}


def decode_mapping(data: JsonValue) -> dict[str, Value | Unknown]:
    if not isinstance(data, dict):
        raise ValueDecodeError("expected a JSON object")
    return {key: decode_value(value) for key, value in data.items()}
