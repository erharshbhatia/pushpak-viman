"""Fixtures: the synthetic customers a scenario runs with.

A bundled fixture is `scenarios/<id>.yaml`. Times are ages (`minutes_ago`), so the same file
gives the same picture on the real clock and on a frozen one. An inline fixture is a bundled
`base` with `data` merged over it (mappings merge, lists replace), or `data` alone.
"""

from collections.abc import Iterable, Mapping
from datetime import timedelta
from decimal import Decimal
from importlib import resources
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from ruamel.yaml import YAML

from connectors_gpucloud.models import (
    Account,
    EventSeverity,
    GpuCapacity,
    GpuHealth,
    GpuType,
    IncidentSeverity,
    IncidentStatus,
    InstanceStatus,
    KnowledgeArticle,
    Quota,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    UsagePeriod,
)
from mock_gpucloud.config import ALL_SCENARIOS
from mock_gpucloud.faults import FaultRule

_PACKAGE = "mock_gpucloud"

MinutesAgo = Annotated[int, Field(ge=0)]


class FixtureModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class XidFixture(FixtureModel):
    code: int
    gpu_index: int
    meaning: str
    minutes_ago: MinutesAgo


class EventFixture(FixtureModel):
    severity: EventSeverity
    kind: str
    message: str
    minutes_ago: MinutesAgo


class InstanceFixture(FixtureModel):
    instance_id: str
    name: str
    gpu_type: GpuType
    region: str
    status: InstanceStatus
    gpus: list[GpuHealth] = Field(min_length=1)
    xid_errors: list[XidFixture] = Field(default_factory=list)
    events: list[EventFixture] = Field(default_factory=list)
    restart_clears_errors: bool = False
    """Whether a finished restart brings the instance back healthy (a software fault) or as it
    was (a hardware fault)."""


class UsageLineFixture(FixtureModel):
    gpu_type: GpuType
    gpu_hours: Decimal
    hourly_rate: Decimal


class UsageFixture(FixtureModel):
    lines: list[UsageLineFixture]
    idle_gpu_hours: Decimal = Decimal(0)


class TicketFixture(FixtureModel):
    ticket_id: str
    instance_id: str | None = None
    category: TicketCategory
    priority: TicketPriority = TicketPriority.NORMAL
    subject: str
    status: TicketStatus = TicketStatus.OPEN
    last_update: str | None = None
    minutes_ago: MinutesAgo


class CustomerFixture(FixtureModel):
    account: Account
    instances: list[InstanceFixture] = Field(default_factory=list)
    usage: dict[UsagePeriod, UsageFixture] = Field(default_factory=dict)
    quotas: list[Quota] = Field(default_factory=list)
    tickets: list[TicketFixture] = Field(default_factory=list)


class IncidentFixture(FixtureModel):
    incident_id: str
    region: str
    title: str
    summary: str
    severity: IncidentSeverity
    status: IncidentStatus
    affected_gpu_types: list[GpuType]
    minutes_ago: MinutesAgo
    next_update_in_minutes: int | None = None

    @property
    def next_update_in(self) -> timedelta | None:
        minutes = self.next_update_in_minutes
        return None if minutes is None else timedelta(minutes=minutes)


class Covers(FixtureModel):
    """What the fixture is made for, shown to a workflow author."""

    intents: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)


class Fixture(FixtureModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    summary: str
    description: str
    covers: Covers = Covers()
    customers: list[CustomerFixture] = Field(min_length=1)
    incidents: list[IncidentFixture] = Field(default_factory=list)
    faults: list[FaultRule] = Field(default_factory=list)


class UnknownFixture(LookupError):
    def __init__(self, fixture_id: str) -> None:
        super().__init__(f"no fixture {fixture_id!r}; bundled: {', '.join(bundled_ids())}")


def bundled_ids() -> list[str]:
    folder = resources.files(_PACKAGE) / "scenarios"
    return sorted(
        entry.name.removesuffix(".yaml")
        for entry in folder.iterdir()
        if entry.name.endswith(".yaml")
    )


def load_bundled(ids: Iterable[str]) -> list[Fixture]:
    wanted = list(ids)
    chosen = bundled_ids() if ALL_SCENARIOS in wanted else list(dict.fromkeys(wanted))
    return [Fixture.model_validate(_raw(fixture_id)) for fixture_id in chosen]


def build_inline(base: str | None, data: Mapping[str, JsonValue]) -> Fixture:
    source: dict[str, Any] = _raw(base) if base is not None else {}
    return Fixture.model_validate(_merge(source, data))


def load_capacity() -> list[GpuCapacity]:
    return [GpuCapacity.model_validate(row) for row in _yaml("data", "capacity.yaml")]


def load_articles() -> list[KnowledgeArticle]:
    return [KnowledgeArticle.model_validate(row) for row in _yaml("data", "knowledge.yaml")]


def _raw(fixture_id: str) -> dict[str, Any]:
    if fixture_id not in bundled_ids():
        raise UnknownFixture(fixture_id)
    document: dict[str, Any] = _yaml("scenarios", f"{fixture_id}.yaml")
    return document


def _yaml(folder: str, name: str) -> Any:
    text = (resources.files(_PACKAGE) / folder / name).read_text(encoding="utf-8")
    return YAML(typ="safe", pure=True).load(text)


def _merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in over.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = _merge(current, value)
        else:
            merged[key] = value
    return merged
