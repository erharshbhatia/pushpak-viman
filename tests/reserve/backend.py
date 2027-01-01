"""The reservations system, in process: its records, its clock and the webhooks it signs."""

import hashlib
import hmac
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

import httpx
from pydantic import BaseModel

from engine.domain.clock import Clock
from engine.tools.errors import ToolError, ToolErrorCategory
from tests.reserve.models import (
    Account,
    AccountRecord,
    ApprovalPageEvent,
    DueRecord,
    FeedbackSave,
    FixtureData,
    PageClick,
    Quote,
    RenewalCreate,
    RenewalEvent,
    RenewalRequest,
    RenewalState,
    Ticket,
    TicketCreate,
)

RENEWAL: Final = "renewal"
APPROVAL_PAGE: Final = "approval_page"
REQUEST_TTL: Final = timedelta(minutes=15)
HOURLY_PRICE: Final = Decimal(2)
SECRETS: Final[Mapping[str, str]] = {
    "RE_SECRET_RENEWAL": "test-renewal-secret",
    "RE_SECRET_APPROVAL_PAGE": "test-approval-page-secret",
}
_SECRET_OF: Final = {
    RENEWAL: SECRETS["RE_SECRET_RENEWAL"],
    APPROVAL_PAGE: SECRETS["RE_SECRET_APPROVAL_PAGE"],
}


@dataclass(slots=True)
class Renewal:
    request_id: str
    key: str
    reservation_id: str
    price: Decimal
    created_at: datetime
    status: RenewalState = RenewalState.PENDING

    def answer(self) -> RenewalRequest:
        return RenewalRequest(
            request_id=self.request_id,
            price=self.price,
            approval_url=f"https://approvals.example.com/{self.request_id}",
        )


@dataclass(slots=True)
class Fault:
    tool: str
    kind: str
    times: int


@dataclass(frozen=True, slots=True)
class WriteCall:
    tool: str
    request: BaseModel
    key: str
    conversation_id: str | None


@dataclass(slots=True)
class ReserveBackend:
    clock: Clock
    engine_url: str = "http://engine.test"
    engine_http: httpx.AsyncClient | None = None
    accounts: list[AccountRecord] = field(default_factory=list)
    renewals: list[Renewal] = field(default_factory=list)
    tickets: dict[str, tuple[str, Ticket]] = field(default_factory=dict)
    """Idempotency key → (account, ticket)."""
    feedback: dict[str, FeedbackSave] = field(default_factory=dict)
    faults: list[Fault] = field(default_factory=list)
    calls: list[tuple[str, BaseModel]] = field(default_factory=list)
    writes: list[WriteCall] = field(default_factory=list)
    """The writes among `calls`, with what the engine sent beside the request."""
    _events: int = 0

    def load(self, fixtures: Sequence[FixtureData]) -> None:
        self.accounts = [account for fixture in fixtures for account in fixture.accounts]
        self.renewals.clear()
        self.tickets.clear()
        self.feedback.clear()
        self.faults.clear()
        self.calls.clear()
        self.writes.clear()

    # --- reads -----------------------------------------------------------------------------

    def accounts_of(self, phone: str) -> list[Account]:
        return [_view(row) for row in self.accounts if row.phone == phone]

    def account(self, account_id: str) -> Account | None:
        row = self._row(account_id)
        return _view(row) if row is not None else None

    def due(self, account_id: str) -> list[DueRecord]:
        row = self._row(account_id)
        renewed = {
            item.reservation_id
            for item in self.renewals
            if self.settled(item).status is RenewalState.APPROVED
        }
        return [
            record
            for record in (row.due if row is not None else ())
            if record.reservation.reservation_id not in renewed
        ]

    def quote(self, account_id: str, reservation_id: str | None, hours: Decimal | None) -> Quote:
        for record in self.due(account_id):
            if record.reservation.reservation_id == reservation_id:
                discount = record.discount
                if discount is not None and self.clock.now().date() > discount.until:
                    discount = None
                price = record.reservation.price
                return Quote(
                    list_price=price,
                    price=price - (discount.amount if discount else 0),
                    discount=discount,
                )
        price = (hours or Decimal(0)) * HOURLY_PRICE
        return Quote(list_price=price, price=price)

    def renewal(self, request_id: str) -> Renewal | None:
        found = next((item for item in self.renewals if item.request_id == request_id), None)
        return self.settled(found) if found is not None else None

    def renewal_by_key(self, key: str) -> Renewal | None:
        return next((item for item in self.renewals if item.key == key), None)

    def tickets_of(self, account_id: str) -> list[Ticket]:
        row = self._row(account_id)
        created = [ticket for owner, ticket in self.tickets.values() if owner == account_id]
        return [*(row.tickets if row is not None else ()), *created]

    def settled(self, renewal: Renewal) -> Renewal:
        """A request nobody decided expires on its own."""
        overdue = self.clock.now() - renewal.created_at >= REQUEST_TTL
        if renewal.status is RenewalState.PENDING and overdue:
            renewal.status = RenewalState.EXPIRED
        return renewal

    # --- writes ----------------------------------------------------------------------------

    def create_renewal(self, request: RenewalCreate, key: str) -> Renewal:
        existing = self.renewal_by_key(key)
        if existing is not None:
            return existing
        renewal = Renewal(
            request_id=f"RNW-{len(self.renewals) + 1:04d}",
            key=key,
            reservation_id=request.reservation_id,
            price=request.price,
            created_at=self.clock.now(),
        )
        self.renewals.append(renewal)
        return renewal

    def create_ticket(self, request: TicketCreate, key: str) -> Ticket:
        if key not in self.tickets:
            ticket = Ticket(
                ticket_id=f"TKT-{1001 + len(self.tickets)}", category=request.category, open=True
            )
            self.tickets[key] = (request.account_id, ticket)
        return self.tickets[key][1]

    # --- faults ----------------------------------------------------------------------------

    def take_fault(self, tool: str) -> str | None:
        for fault in self.faults:
            if fault.tool == tool and fault.times > 0:
                fault.times -= 1
                return fault.kind
        return None

    # --- webhooks --------------------------------------------------------------------------

    async def send_decision(self, renewal: Renewal) -> str | None:
        """The refusal, or None when the engine accepted it."""
        return await self._send(
            RENEWAL,
            RenewalEvent(
                event_id=self._event_id(),
                request_id=renewal.request_id,
                status=renewal.status,
                price=renewal.price,
                occurred_at=self.clock.now(),
            ),
        )

    async def send_page_click(self, renewal: Renewal, status: PageClick) -> str | None:
        return await self._send(
            APPROVAL_PAGE,
            ApprovalPageEvent(
                event_id=self._event_id(), request_id=renewal.request_id, status=status
            ),
        )

    async def _send(self, source: str, event: BaseModel) -> str | None:
        assert self.engine_http is not None, "this backend has no engine to call"
        body = event.model_dump_json().encode()
        digest = hmac.new(_SECRET_OF[source].encode(), body, hashlib.sha256).hexdigest()
        response = await self.engine_http.post(
            f"{self.engine_url}/v1/webhooks/{source}",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Signature-256": f"sha256={digest}",
            },
        )
        if response.is_success:
            return None
        return f"the engine refused the {source} webhook: HTTP {response.status_code}"

    def _event_id(self) -> str:
        self._events += 1
        return f"evt-{self._events:04d}"

    def _row(self, account_id: str) -> AccountRecord | None:
        return next((row for row in self.accounts if row.account_id == account_id), None)


def fault_error(kind: str) -> ToolError:
    """`business_error.<CODE>`, `timeout` (nothing is known about a write), or `error`."""
    if kind.startswith("business_error."):
        code = kind.removeprefix("business_error.")
        return ToolError(
            ToolErrorCategory.BUSINESS_REJECTION, business_reason=code, message=f"injected {code}"
        )
    if kind == "timeout":
        return ToolError(ToolErrorCategory.UNKNOWN_OUTCOME, message="injected timeout")
    return ToolError(ToolErrorCategory.INVALID_INPUT, message="injected error", sent=False)


def _view(row: AccountRecord) -> Account:
    return Account(account_id=row.account_id, name=row.name, phone=row.phone)
