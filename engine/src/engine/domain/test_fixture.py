"""Synthetic test data for an isolated world, never a live customer record."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from engine.domain.values import JsonValue


class FixtureOrigin(StrEnum):
    HAND = "HAND"
    GENERATED = "GENERATED"
    DESCRIBED = "DESCRIBED"


@dataclass(frozen=True, slots=True, kw_only=True)
class TestFixture:
    __test__ = False

    id: str
    tenant_id: str
    base: str | None
    data: Mapping[str, JsonValue]
    covers: tuple[str, ...]
    origin: FixtureOrigin
    created_by: str
    revision: int = 1
