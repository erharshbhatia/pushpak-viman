"""The shared vocabulary of start inputs and offers (graph-format §2.7).

A root graph's `accepts` and `offers` name entries of one vocabulary, so `customer_ref` in one
graph is the same thing, with the same type, as in another. Tenant packages register the
entries through their extension hook (`GraphExtensions.vocabulary`); the engine names none.

An entry's type never changes: registering a known name with another definition is refused
(a different type is a new name). Entry types are values, not records: primitives, enums, and
lists or maps of those. Start inputs carry identity and choice values; records are business
data, which never crosses between runs this way, and the runtime checks a
start value without the tenant's type registry.

The entry holding the confirmed customer reference may name its `customer_scheme`: the
reference is `<scheme>:<id>` (a `CustomerRef`), and such an entry is filled with the `<id>`
only, the way the customer types it, so one entry holds the same kind of value whichever
source filled it; a reference of another scheme does not fill it.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from engine.graph.types import TypeParseError, TypeRef, named_types_in, parse_type

if TYPE_CHECKING:
    from engine.graph.spec.graph import GraphSpec

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
CONFIRMED_CUSTOMER_TYPE = "string"


@dataclass(frozen=True, slots=True, kw_only=True)
class VocabularyEntry:
    """One shared name: its type (graph type text), what it means, and whether it is PII."""

    name: str
    type: str
    description: str
    pii: bool = False
    holds_confirmed_customer: bool = False
    """The entry the confirmed customer reference fills (at most one; type `string`)."""
    customer_scheme: str | None = None
    """Only with `holds_confirmed_customer`: the reference's scheme; the entry then holds the
    bare `<id>` of a `<scheme>:<id>` reference, and a reference of another scheme does not
    fill it. Unset: the whole reference fills it."""

    @property
    def type_ref(self) -> TypeRef:
        parsed = parse_type(self.type)
        if isinstance(parsed, TypeParseError):  # refused by `register`
            raise VocabularyError(parsed.message)
        return parsed


class VocabularyError(ValueError):
    """A vocabulary entry that cannot be registered."""


class Vocabulary(Protocol):
    def get(self, name: str) -> VocabularyEntry | None: ...

    def entries(self) -> Iterable[VocabularyEntry]: ...

    def confirmed_customer_entry(self) -> VocabularyEntry | None: ...


class InMemoryVocabulary:
    """The vocabulary tenant hooks fill at bootstrap and tests fill directly."""

    def __init__(self, entries: Iterable[VocabularyEntry] = ()) -> None:
        self._entries: dict[str, VocabularyEntry] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: VocabularyEntry) -> None:
        problem = _entry_problem(entry)
        if problem is not None:
            raise VocabularyError(f"vocabulary entry '{entry.name}': {problem}")
        known = self._entries.get(entry.name)
        if known is not None and known != entry:
            raise VocabularyError(
                f"vocabulary entry '{entry.name}' is already registered differently; "
                "an entry never changes (a different type is a new name)"
            )
        holder = self.confirmed_customer_entry()
        if entry.holds_confirmed_customer and holder is not None and holder.name != entry.name:
            raise VocabularyError(
                f"vocabulary entry '{entry.name}': '{holder.name}' already holds the confirmed "
                "customer reference (at most one entry does)"
            )
        self._entries[entry.name] = entry

    def get(self, name: str) -> VocabularyEntry | None:
        return self._entries.get(name)

    def entries(self) -> tuple[VocabularyEntry, ...]:
        return tuple(self._entries[name] for name in sorted(self._entries))

    def confirmed_customer_entry(self) -> VocabularyEntry | None:
        return next((e for e in self._entries.values() if e.holds_confirmed_customer), None)


def _entry_problem(entry: VocabularyEntry) -> str | None:
    if not _NAME.match(entry.name):
        return "the name must be lower case letters, digits and '_', starting with a letter"
    if not entry.description.strip():
        return "it needs a description"
    parsed = parse_type(entry.type)
    if isinstance(parsed, TypeParseError):
        return f"type: {parsed.message}"
    if any(True for _ in named_types_in(parsed)):
        return f"type '{entry.type}' names a record type; entries hold values, not records"
    if entry.holds_confirmed_customer and entry.type.strip() != CONFIRMED_CUSTOMER_TYPE:
        return "the entry holding the confirmed customer reference must have type 'string'"
    if entry.customer_scheme is not None:
        if not entry.holds_confirmed_customer:
            return "only the entry holding the confirmed customer reference has a customer_scheme"
        if not _NAME.match(entry.customer_scheme):
            return "customer_scheme must be lower case letters, digits and '_' (a letter first)"
    return None


def vocabulary_mismatch(spec: "GraphSpec", vocabulary: Vocabulary) -> tuple[str, ...]:
    """The names `spec` accepts that the vocabulary no longer has with the slot's type. A
    stored graph published before an entry was removed or retyped still runs, but its new
    starts take no inputs; V039 refuses such a graph at publish time."""
    mismatched: list[str] = []
    for name, slot_name in spec.accepted_slots().items():
        entry = vocabulary.get(name)
        slot = spec.context.get(slot_name)
        declared = parse_type(slot.type) if slot is not None else None
        if (
            entry is None
            or declared is None
            or isinstance(declared, TypeParseError)
            or declared != entry.type_ref
        ):
            mismatched.append(name)
    return tuple(mismatched)
