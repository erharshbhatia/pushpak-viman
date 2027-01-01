"""Result values shared by every repository."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Created[T]:
    """An idempotent insert created a new row."""

    value: T


@dataclass(frozen=True, slots=True)
class Existing[T]:
    """An idempotent insert found the row already there; `value` is the stored row."""

    value: T


type InsertResult[T] = Created[T] | Existing[T]


@dataclass(frozen=True, slots=True)
class Cursor:
    """Opaque keyset-pagination position. Only the repository that issued it interprets it."""

    token: str


@dataclass(frozen=True, slots=True)
class Page[T]:
    """One bounded page of a list. `next_cursor` is None on the last page."""

    items: tuple[T, ...]
    next_cursor: Cursor | None = None
