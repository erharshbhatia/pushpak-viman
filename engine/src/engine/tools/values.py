"""Validated tool data → expression values (`engine.expr.unknown.Value`).

Models become maps, enums their values, `Decimal` and aware `datetime` stay as they are, and
calendar dates become ISO strings (`Value` has no date type; ISO dates compare and render
correctly). With `omit_none`, `None` fields are dropped so graphs read them as `UNKNOWN`.
"""

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel

from engine.domain.outcome import StoredAttachment
from engine.expr.unknown import Value


def to_value(data: object, *, omit_none: bool = False) -> Value:
    if data is None or isinstance(data, bool | int | str | Decimal | timedelta):
        return data
    if isinstance(data, float):
        return data
    if isinstance(data, Enum):
        return to_value(data.value)
    if isinstance(data, datetime):
        return data
    if isinstance(data, date):
        return data.isoformat()
    if isinstance(data, StoredAttachment):
        # Use the attachment's field exclusions while retaining its graph field names.
        data = data.model_dump(by_alias=False)
    if isinstance(data, BaseModel):
        return {
            (info.alias or name): to_value(getattr(data, name), omit_none=omit_none)
            for name, info in type(data).model_fields.items()
            if not (omit_none and getattr(data, name) is None)
        }
    if isinstance(data, Mapping):
        return {
            str(key): to_value(item, omit_none=omit_none)
            for key, item in data.items()
            if not (omit_none and item is None)
        }
    if isinstance(data, list | tuple):
        return [to_value(item, omit_none=omit_none) for item in data]
    raise TypeError(f"cannot express a {type(data).__name__} as an expression value")
