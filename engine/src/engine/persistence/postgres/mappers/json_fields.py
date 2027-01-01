"""Typed reads of JSON documents stored in JSONB columns (mappers only).

Stored documents were written by these mappers; a shape mismatch means corrupt data and
raises `ValueDecodeError` instead of being guessed around.
"""

from datetime import datetime
from uuid import UUID

from engine.domain.values import JsonValue, ValueDecodeError


def obj(data: JsonValue, what: str) -> dict[str, JsonValue]:
    if not isinstance(data, dict):
        raise ValueDecodeError(f"{what}: expected an object")
    return data


def arr(data: JsonValue, what: str) -> list[JsonValue]:
    if not isinstance(data, list):
        raise ValueDecodeError(f"{what}: expected a list")
    return data


def string(data: JsonValue, what: str) -> str:
    if not isinstance(data, str):
        raise ValueDecodeError(f"{what}: expected a string")
    return data


def opt_string(data: JsonValue, what: str) -> str | None:
    return None if data is None else string(data, what)


def integer(data: JsonValue, what: str) -> int:
    if not isinstance(data, int) or isinstance(data, bool):
        raise ValueDecodeError(f"{what}: expected an integer")
    return data


def number(data: JsonValue, what: str) -> float:
    if not isinstance(data, int | float) or isinstance(data, bool):
        raise ValueDecodeError(f"{what}: expected a number")
    return float(data)


def boolean(data: JsonValue, what: str) -> bool:
    if not isinstance(data, bool):
        raise ValueDecodeError(f"{what}: expected a boolean")
    return data


def timestamp(data: JsonValue, what: str) -> datetime:
    return datetime.fromisoformat(string(data, what))


def opt_timestamp(data: JsonValue, what: str) -> datetime | None:
    return None if data is None else timestamp(data, what)


def opt_uuid(data: JsonValue, what: str) -> UUID | None:
    return None if data is None else UUID(string(data, what))


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def uuid_text(value: UUID | None) -> str | None:
    return None if value is None else str(value)
