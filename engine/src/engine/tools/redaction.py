"""PII redaction for stored evidence (`tool_call.request`).

Connectors mark personal fields in their models with `Field(json_schema_extra=PII)`; the
redactor collects those field names (and aliases) from every operation's request and response
types and replaces their values, at any depth of the stored JSON, with `REDACTED`. Evidence
keeps its shape (which keys were present) without the personal values.
"""

from collections.abc import Iterable
from typing import Any

from engine.domain.values import JsonValue
from engine.graph.pii import personal_data
from engine.tools.sdk import OperationSpec

REDACTED = "[REDACTED]"


class PiiRedactor:
    def __init__(self, keys: Iterable[str] = (), *, everything: bool = False) -> None:
        self._keys = frozenset(keys)
        self._everything = everything

    @property
    def keys(self) -> frozenset[str]:
        return self._keys

    @classmethod
    def for_type(cls, annotation: Any) -> "PiiRedactor":
        """For values of one type; it hides all of a value that is personal as a whole."""
        found = personal_data(annotation)
        return cls(found.fields, everything=found.whole)

    @classmethod
    def for_operations(cls, specs: Iterable[OperationSpec]) -> "PiiRedactor":
        keys: set[str] = set()
        for spec in specs:
            for part in (spec.request, spec.response):
                found = personal_data(part)
                if found.whole:
                    # Stored evidence is redacted by field name, and this has none.
                    raise ValueError(
                        f"operation '{spec.name}' marks a whole value as PII; mark a named field"
                    )
                keys |= found.fields
        return cls(keys)

    def redact(self, data: JsonValue) -> JsonValue:
        if self._everything:
            return None if data is None else REDACTED
        if not self._keys:
            return data
        if isinstance(data, dict):
            return {
                key: REDACTED if key in self._keys and item is not None else self.redact(item)
                for key, item in data.items()
            }
        if isinstance(data, list):
            return [self.redact(item) for item in data]
        return data


def pii_fields(annotation: Any) -> set[str]:
    """Names and aliases of fields marked `PII` in `annotation` and the models it contains."""
    return set(personal_data(annotation).fields)
