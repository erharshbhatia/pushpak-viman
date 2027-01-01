"""The test tenant in the simulator (`SIM_PROVIDER=tests.reserve.provider:provider`)."""

from collections.abc import Mapping, Sequence
from typing import Final

import httpx
from pydantic import ValidationError

from engine.application.builder.generation import StatusControl
from engine.application.builder.ports import CustomerOption, FixtureOption, InlineFixture
from engine.domain.clock import Clock
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.provider import LiveBackend, MockBackend
from simulator.spec import FaultSpec
from tests.reserve.backend import (
    APPROVAL_PAGE,
    RENEWAL,
    REQUEST_TTL,
    SECRETS,
    Fault,
    Renewal,
    ReserveBackend,
)
from tests.reserve.connector import LOST_REPLY, ReserveConnector
from tests.reserve.extension import HOOK
from tests.reserve.fixtures import BUNDLED, bundled, resolved
from tests.reserve.models import FixtureData, PageClick, RenewalState

PROVIDER: Final = "tests.reserve.provider:provider"
UNKNOWN_CONTACT: Final = "5550100099"
DECISIONS: Final = tuple(s.value for s in RenewalState if s is not RenewalState.PENDING)
PAGE_CLICKS: Final = tuple(click.value for click in PageClick)
FAULTS: Final = ("error", "timeout", LOST_REPLY)


class ReserveWorld:
    """`MockWorld` over the in-process backend."""

    def __init__(self, backend: ReserveBackend) -> None:
        self._backend = backend
        self._loaded: dict[str, FixtureData] = {}
        self.fixture_label: str | None = None

    async def load_fixture(self, fixture: str | InlineFixture | None) -> ActionFailed | None:
        self.fixture_label = None
        if isinstance(fixture, InlineFixture):
            return await self.load_fixtures([fixture])
        names = [fixture] if fixture is not None else list(BUNDLED)
        data = {name: bundled(name) for name in names}
        missing = [name for name, value in data.items() if value is None]
        if missing:
            return ActionFailed(f"mock fixture {missing[0]!r}: HTTP 404: unknown fixture")
        self._load({name: FixtureData.model_validate(value) for name, value in data.items()})
        if fixture is not None:
            self.fixture_label = self._loaded[fixture].summary
        return None

    async def load_fixtures(self, fixtures: Sequence[InlineFixture]) -> ActionFailed | None:
        self.fixture_label = None
        loaded: dict[str, FixtureData] = {}
        for index, fixture in enumerate(fixtures):
            data = resolved(fixture.base, fixture.data)
            if data is None:
                return ActionFailed(f"mock fixture inline data: unknown base {fixture.base!r}")
            try:
                loaded[f"inline-{index + 1}"] = FixtureData.model_validate(data)
            except ValidationError as error:
                return ActionFailed(f"mock fixture inline data: {error.errors()[0]['msg']}")
        self._load(loaded)
        return None

    def _load(self, fixtures: dict[str, FixtureData]) -> None:
        self._loaded = fixtures
        self._backend.load(list(fixtures.values()))

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        if event.payload:
            return ActionFailed(f"event payload keys ({', '.join(event.payload)}) not supported")
        if event.source not in (RENEWAL, APPROVAL_PAGE):
            return ActionFailed(f"unknown event source {event.source!r}")
        renewal = self._backend.renewal(event.key)
        if renewal is None:
            return ActionFailed(f"there is no renewal request {event.key}")
        refusal = await self._apply(renewal, event)
        return ActionFailed(refusal) if refusal is not None else None

    async def _apply(self, renewal: Renewal, event: ResolvedEvent) -> str | None:
        """`deliver` on the hint source sends the click and leaves the request undecided."""
        status = event.status or ""
        if event.source == APPROVAL_PAGE and event.mode == "deliver":
            if status not in PAGE_CLICKS:
                return f"approval page status must be one of {list(PAGE_CLICKS)}, got {status}"
            return await self._backend.send_page_click(renewal, PageClick(status))
        if status not in DECISIONS:
            return f"renewal status must be one of {list(DECISIONS)}, got {status}"
        if renewal.status is not RenewalState.PENDING and renewal.status != status:
            return f"renewal {renewal.request_id} is already {renewal.status}"
        renewal.status = RenewalState(status)
        if event.mode == "settled_hint":
            return await self._backend.send_page_click(renewal, PageClick.APPROVE)
        return await self._backend.send_decision(renewal) if event.mode == "deliver" else None

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None:
        if fault.kind not in FAULTS and not fault.kind.startswith("business_error."):
            return ActionFailed(f"fault kind {fault.kind!r} is not supported (use {FAULTS})")
        self._backend.faults.append(Fault(fault.tool, fault.kind, fault.times))
        return None

    async def created_count(self, kind: str) -> int:
        records = {
            "renewals": self._backend.renewals,
            "tickets": self._backend.tickets,
            "feedback": self._backend.feedback,
        }.get(kind)
        return len(records) if records is not None else 0

    async def latest_key(self, source: str) -> str | None:
        renewals = self._backend.renewals
        return renewals[-1].request_id if renewals else None

    async def customers(self) -> Sequence[CustomerOption]:
        rows = {
            (name, account.phone): CustomerOption(
                fixture=name, user_key=account.phone, label=account.name, summary=data.summary
            )
            for name, data in self._loaded.items()
            for account in reversed(data.accounts)
        }
        return list(rows.values())

    async def fixtures(self) -> Sequence[FixtureOption]:
        await self.load_fixture(None)
        return [
            FixtureOption(
                id=name,
                title=data.summary,
                summary=data.summary,
                intents=data.covers.intents,
                tools=data.covers.tools,
            )
            for name, data in self._loaded.items()
        ]


async def _nothing_to_close() -> None:
    return None


class ReserveProvider:
    extension_hook = HOOK
    secrets: Mapping[str, str] = SECRETS
    event_statuses: Mapping[str, tuple[str, ...]] = {
        RENEWAL: DECISIONS,
        APPROVAL_PAGE: PAGE_CLICKS,
    }
    unknown_contact = UNKNOWN_CONTACT

    def status_controls(self) -> tuple[StatusControl, ...]:
        return (
            StatusControl(
                source=RENEWAL,
                hint=APPROVAL_PAGE,
                read_tool="renewals.get_status",
                read_field="status",
                settle_statuses=frozenset(DECISIONS),
                pending_status=RenewalState.PENDING.value,
                expires_after_seconds=int(REQUEST_TTL.total_seconds()),
                collection_changes=(("reservations.list_due", RenewalState.APPROVED.value),),
                snapshot_reads=frozenset({"reservations.get_quote"}),
            ),
        )

    def open_mock(
        self, *, clock: Clock, engine_url: str, engine_http: httpx.AsyncClient
    ) -> MockBackend:
        backend = ReserveBackend(clock, engine_url, engine_http)
        return MockBackend(
            world=ReserveWorld(backend),
            connector=ReserveConnector(backend),
            aclose=_nothing_to_close,
        )

    def live_backend(self) -> LiveBackend:
        raise ValueError("the test tenant has no live API")


provider = ReserveProvider()
