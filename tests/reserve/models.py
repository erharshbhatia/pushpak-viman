"""The contracts of the invented reservations API."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from engine.tools.sdk import value_labels

ACCOUNT_ID_PATTERN: Final = r"^acct-\d{4}$"
PHONE_PATTERN: Final = r"^\d{10}$"


class ReserveModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


@value_labels({"A100": "A100 GPUs", "H100": "H100 GPUs", "FLEX": "Flexible GPU hours"})
class Pool(StrEnum):
    A100 = "A100"
    H100 = "H100"
    FLEX = "FLEX"


@value_labels({"EMAIL": "Email", "CONSOLE": "Console", "SLACK": "Slack"})
class Channel(StrEnum):
    EMAIL = "EMAIL"
    CONSOLE = "CONSOLE"
    SLACK = "SLACK"


@value_labels(
    {
        "PENDING": "Waiting for approval",
        "APPROVED": "Approved",
        "REJECTED": "Rejected",
        "EXPIRED": "Expired",
        "WITHDRAWN": "Withdrawn",
    }
)
class RenewalState(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    WITHDRAWN = "WITHDRAWN"


class TicketCategory(StrEnum):
    HARDWARE = "HARDWARE"
    NETWORK = "NETWORK"
    COST = "COST"


class Account(ReserveModel):
    account_id: str
    name: str
    phone: str | None = None


class DueReservation(ReserveModel):
    reservation_id: str
    pool: Pool
    pool_label: str
    term: str
    price: Decimal
    ends_on: date


class Discount(ReserveModel):
    amount: Decimal
    until: date


class Quote(ReserveModel):
    list_price: Decimal
    price: Decimal
    discount: Discount | None = None


class RenewalRequest(ReserveModel):
    request_id: str
    price: Decimal
    approval_url: str


class RenewalStatus(ReserveModel):
    request_id: str
    status: RenewalState
    price: Decimal


class Ticket(ReserveModel):
    ticket_id: str
    category: TicketCategory
    open: bool


class FeedbackSaved(ReserveModel):
    saved: bool


class UtilisationReport(ReserveModel):
    average_percent: Decimal


class RenewalEvent(ReserveModel):
    """The approver's decision, sent by the reservations system itself."""

    event_id: str
    request_id: str
    status: RenewalState
    price: Decimal
    occurred_at: datetime


@value_labels(
    {
        "clicked_approve": "Approve was clicked (not yet confirmed)",
        "clicked_reject": "Reject was clicked (not yet confirmed)",
    }
)
class PageClick(StrEnum):
    APPROVE = "clicked_approve"
    REJECT = "clicked_reject"


class ApprovalPageEvent(ReserveModel):
    """The approval page saw a click. It proves nothing about the renewal."""

    event_id: str
    request_id: str
    status: PageClick


# --- requests -----------------------------------------------------------------------------

AccountId = Annotated[str, Field(title="Account ID", pattern=ACCOUNT_ID_PATTERN)]


class PhoneLookup(ReserveModel):
    phone: str


class AccountLookup(ReserveModel):
    account_id: str


class OfAccount(ReserveModel):
    account_id: AccountId


class QuoteRequest(ReserveModel):
    account_id: AccountId
    reservation_id: str | None = None
    hours: Decimal | None = None


class RenewalCreate(ReserveModel):
    account_id: AccountId
    reservation_id: str
    price: Decimal
    channel: Annotated[Channel, Field(title="Send to")]


class RenewalLookup(ReserveModel):
    request_id: str


class TicketCreate(ReserveModel):
    account_id: AccountId
    category: TicketCategory
    detail: str


class FeedbackSave(ReserveModel):
    account_id: str | None = None
    contact: str
    topic: str
    rating: int
    comment: str


class UtilisationRequest(ReserveModel):
    account_id: AccountId
    period: str


# --- fixtures -----------------------------------------------------------------------------


class DueRecord(ReserveModel):
    reservation: DueReservation
    discount: Discount | None = None


class AccountRecord(ReserveModel):
    account_id: Annotated[str, Field(pattern=ACCOUNT_ID_PATTERN)]
    name: str
    phone: Annotated[str, Field(pattern=PHONE_PATTERN)]
    due: tuple[DueRecord, ...] = ()
    tickets: tuple[Ticket, ...] = ()


class Covers(ReserveModel):
    intents: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()


class FixtureData(ReserveModel):
    """The customers of one fixture file, or of an inline fixture laid over one."""

    summary: str = ""
    covers: Covers = Covers()
    accounts: tuple[AccountRecord, ...] = ()
