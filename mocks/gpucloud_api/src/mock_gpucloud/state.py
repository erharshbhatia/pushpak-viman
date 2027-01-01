"""The mock's state: loaded fixtures, what was created, and the rules of each write."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from connectors_gpucloud.models import (
    Account,
    ApiErrorCode,
    CreateTicketRequest,
    EventSeverity,
    FeedbackRequest,
    GpuCapacity,
    Incident,
    Instance,
    InstanceEvent,
    InstanceHealth,
    InstanceOperation,
    InstanceOperationEvent,
    InstanceStatus,
    KnowledgeArticle,
    OperationKind,
    OperationStatus,
    Quota,
    QuotaIncrease,
    QuotaIncreaseRequest,
    QuotaRequestStatus,
    Ticket,
    TicketStatus,
    UsageLine,
    UsagePeriod,
    UsageSummary,
)
from mock_gpucloud.clock import MockClock
from mock_gpucloud.errors import ApiError
from mock_gpucloud.fixtures import (
    CustomerFixture,
    Fixture,
    InstanceFixture,
    TicketFixture,
    UsageFixture,
)
from mock_gpucloud.records import Records
from mock_gpucloud.telemetry import event_views, health_view

CURRENCY = "INR"
PHONE_DIGITS = 10


class FixtureConflict(ValueError):
    """Two loaded fixtures use the same account, phone or email."""


@dataclass(slots=True)
class LiveInstance:
    """An instance and what restarts did to it since the fixture was loaded."""

    fixture: InstanceFixture
    status: InstanceStatus
    cleared: bool = False
    history: list[InstanceEvent] = field(default_factory=list)

    def view(self) -> Instance:
        source = self.fixture
        return Instance(
            instance_id=source.instance_id,
            name=source.name,
            gpu_type=source.gpu_type,
            gpu_count=len(source.gpus),
            region=source.region,
            status=self.status,
        )


@dataclass(slots=True)
class LiveCustomer:
    fixture: CustomerFixture
    fixture_id: str
    fixture_summary: str
    instances: dict[str, LiveInstance]

    @property
    def account(self) -> Account:
        return self.fixture.account


class MockState:
    def __init__(
        self, *, clock: MockClock, capacity: list[GpuCapacity], articles: list[KnowledgeArticle]
    ) -> None:
        self.clock = clock
        self.capacity = capacity
        self.articles = articles
        self.fixtures: list[Fixture] = []
        self.records = Records()
        self._customers: dict[str, LiveCustomer] = {}
        self._loaded_at = clock.now()

    # --- fixtures --------------------------------------------------------------------------

    def load(self, fixtures: list[Fixture]) -> None:
        """Replace everything with `fixtures`; nothing changes when they conflict."""
        customers: dict[str, LiveCustomer] = {}
        taken: set[str] = set()
        for fixture in fixtures:
            for customer in fixture.customers:
                account = customer.account
                keys = {account.account_id, account.email.lower(), _digits(account.phone)}
                if keys & taken:
                    raise FixtureConflict(f"{fixture.id}: {account.account_id} is already loaded")
                taken |= keys
                customers[account.account_id] = LiveCustomer(
                    fixture=customer,
                    fixture_id=fixture.id,
                    fixture_summary=fixture.summary,
                    instances={
                        item.instance_id: LiveInstance(item, item.status)
                        for item in customer.instances
                    },
                )
        self.fixtures = fixtures
        self.records = Records()
        self._customers = customers
        self._loaded_at = self.clock.now()
        for live in customers.values():
            for ticket in live.fixture.tickets:
                self.records.tickets[ticket.ticket_id] = self._ticket(live, ticket)

    def customers(self) -> list[LiveCustomer]:
        return list(self._customers.values())

    # --- reads -----------------------------------------------------------------------------

    def customer(self, account_id: str) -> LiveCustomer:
        found = self._customers.get(account_id)
        if found is None:
            raise ApiError(ApiErrorCode.NOT_FOUND, "No account matches")
        return found

    def own_customer(self, account_id: str, contact: str) -> LiveCustomer:
        """The account, when `contact` is its registered phone number or email address."""
        found = self.customer(account_id)
        phone = _digits(contact)
        by_phone = len(phone) == PHONE_DIGITS and phone == _digits(found.account.phone)
        if not by_phone and contact.lower() != found.account.email.lower():
            raise ApiError(ApiErrorCode.NOT_FOUND, "No account matches")
        return found

    def find_account(self, identifier: str) -> Account:
        wanted = identifier.strip()
        phone = _digits(wanted)
        for live in self._customers.values():
            account = live.account
            if wanted.upper() == account.account_id or wanted.lower() == account.email.lower():
                return account
            if len(phone) == PHONE_DIGITS and phone == _digits(account.phone):
                return account
        raise ApiError(ApiErrorCode.NOT_FOUND, "No account matches")

    def instance(self, account_id: str, instance_id: str) -> LiveInstance:
        """The account's own instance; another account's is as unknown as a wrong ID."""
        found = self.customer(account_id).instances.get(instance_id)
        if found is None:
            raise ApiError(ApiErrorCode.NOT_FOUND, f"No instance {instance_id} in this account")
        return found

    def health(self, account_id: str, instance_id: str) -> InstanceHealth:
        live = self.instance(account_id, instance_id)
        return health_view(
            live.fixture,
            status=live.status,
            cleared=live.cleared,
            loaded_at=self._loaded_at,
            now=self.clock.now(),
        )

    def events(self, account_id: str, instance_id: str, *, hours: int) -> list[InstanceEvent]:
        live = self.instance(account_id, instance_id)
        rows = [*live.history, *event_views(live.fixture, loaded_at=self._loaded_at)]
        since = self.clock.now() - timedelta(hours=hours)
        recent = [row for row in rows if row.occurred_at >= since]
        return sorted(recent, key=lambda row: row.occurred_at, reverse=True)

    def incidents(self, region: str | None) -> list[Incident]:
        return [
            Incident(
                incident_id=item.incident_id,
                region=item.region,
                title=item.title,
                summary=item.summary,
                severity=item.severity,
                status=item.status,
                affected_gpu_types=item.affected_gpu_types,
                started_at=self._ago(item.minutes_ago),
                next_update_at=self._loaded_at + item.next_update_in
                if item.next_update_in is not None
                else None,
            )
            for fixture in self.fixtures
            for item in fixture.incidents
            if region is None or item.region == region
        ]

    def usage(self, account_id: str, period: UsagePeriod) -> UsageSummary:
        fixture = self.customer(account_id).fixture.usage.get(period, UsageFixture(lines=[]))
        start, end = _period(period, self.clock.now().date())
        lines = [
            UsageLine(
                gpu_type=line.gpu_type,
                gpu_hours=line.gpu_hours,
                hourly_rate=line.hourly_rate,
                cost=(line.gpu_hours * line.hourly_rate).quantize(Decimal("0.01")),
            )
            for line in fixture.lines
        ]
        return UsageSummary(
            account_id=account_id,
            period=period,
            period_start=start,
            period_end=end,
            gpu_hours=sum((line.gpu_hours for line in lines), Decimal(0)),
            idle_gpu_hours=fixture.idle_gpu_hours,
            total_cost=sum((line.cost for line in lines), Decimal("0.00")),
            currency=CURRENCY,
            lines=lines,
        )

    def quotas(self, account_id: str) -> list[Quota]:
        return self.customer(account_id).fixture.quotas

    def operation(self, account_id: str, operation_id: str) -> InstanceOperation:
        if self.records.operation_accounts.get(operation_id) != account_id:
            raise ApiError(ApiErrorCode.NOT_FOUND, f"No operation {operation_id}")
        return self.records.operations[operation_id]

    def operation_by_key(self, account_id: str, key: str) -> InstanceOperation:
        operation_id = self.records.created_under("operation", key)
        if operation_id is None:
            raise ApiError(ApiErrorCode.NOT_FOUND, "No operation was created under this key")
        return self.operation(account_id, operation_id)

    def ticket(self, account_id: str, ticket_id: str) -> Ticket:
        found = self.records.tickets.get(ticket_id)
        if found is None or found.account_id != account_id:
            raise ApiError(ApiErrorCode.NOT_FOUND, f"No ticket {ticket_id}")
        return found

    # --- writes ----------------------------------------------------------------------------

    def restart(self, account_id: str, instance_id: str, *, key: str) -> InstanceOperation:
        live = self.instance(account_id, instance_id)

        def create() -> str:
            if live.status is InstanceStatus.RESTARTING:
                raise ApiError(
                    ApiErrorCode.OPERATION_IN_PROGRESS, "A restart of this instance is running"
                )
            if live.status is InstanceStatus.STOPPED:
                raise ApiError(ApiErrorCode.INSTANCE_STOPPED, "The instance is stopped")
            operation_id = self.records.next_id("op")
            self.records.operations[operation_id] = InstanceOperation(
                operation_id=operation_id,
                instance_id=instance_id,
                kind=OperationKind.RESTART,
                status=OperationStatus.IN_PROGRESS,
                requested_at=self.clock.now(),
            )
            self.records.operation_accounts[operation_id] = account_id
            live.status = InstanceStatus.RESTARTING
            return operation_id

        return self.records.operations[self.records.once("operation", key, create)]

    def finish_operation(
        self, operation_id: str, status: OperationStatus, *, detail: str | None = None
    ) -> InstanceOperationEvent:
        """End an operation (once) and return its callback; repeating the same final status
        returns the same event."""
        operation = self.records.operations.get(operation_id)
        if operation is None:
            raise ApiError(ApiErrorCode.NOT_FOUND, f"No operation {operation_id}")
        if operation.status is OperationStatus.IN_PROGRESS:
            operation = operation.model_copy(
                update={"status": status, "finished_at": self.clock.now(), "detail": detail}
            )
            self.records.operations[operation_id] = operation
            self._apply_restart(operation)
        elif operation.status is not status:
            raise ApiError(
                ApiErrorCode.OPERATION_IN_PROGRESS,
                f"{operation_id} already ended as {operation.status}",
            )
        assert operation.finished_at is not None
        return InstanceOperationEvent(
            event_id=f"evt-{operation_id}-{status.value.lower()}",
            operation_id=operation_id,
            instance_id=operation.instance_id,
            status=status,
            occurred_at=operation.finished_at,
            detail=operation.detail,
        )

    def open_ticket(self, account_id: str, request: CreateTicketRequest, *, key: str) -> Ticket:
        self.customer(account_id)
        if request.instance_id is not None:
            self.instance(account_id, request.instance_id)

        def create() -> str:
            ticket_id = self.records.next_id("TCK")
            now = self.clock.now()
            self.records.tickets[ticket_id] = Ticket(
                ticket_id=ticket_id,
                account_id=account_id,
                instance_id=request.instance_id,
                category=request.category,
                priority=request.priority,
                subject=request.subject,
                status=TicketStatus.OPEN,
                created_at=now,
                updated_at=now,
            )
            return ticket_id

        return self.records.tickets[self.records.once("ticket", key, create)]

    def request_quota(
        self, account_id: str, request: QuotaIncreaseRequest, *, key: str
    ) -> QuotaIncrease:
        quota = next(
            (row for row in self.quotas(account_id) if row.quota_id == request.quota_id), None
        )
        if quota is None:
            raise ApiError(ApiErrorCode.NOT_FOUND, f"No quota {request.quota_id}")

        def create() -> str:
            if request.requested_limit <= quota.limit:
                raise ApiError(ApiErrorCode.LIMIT_NOT_HIGHER, f"The limit is already {quota.limit}")
            for request_id, row in self.records.quota_requests.items():
                same_account = self.records.quota_accounts[request_id] == account_id
                if same_account and row.quota_id == quota.quota_id:
                    raise ApiError(
                        ApiErrorCode.REQUEST_ALREADY_OPEN, f"{request_id} is still under review"
                    )
            request_id = self.records.next_id("QR")
            self.records.quota_requests[request_id] = QuotaIncrease(
                request_id=request_id,
                quota_id=quota.quota_id,
                current_limit=quota.limit,
                requested_limit=request.requested_limit,
                status=QuotaRequestStatus.UNDER_REVIEW,
                created_at=self.clock.now(),
            )
            self.records.quota_accounts[request_id] = account_id
            return request_id

        return self.records.quota_requests[self.records.once("quota", key, create)]

    def save_feedback(self, request: FeedbackRequest, *, key: str) -> str:
        def create() -> str:
            self.records.feedback.append(request)
            return self.records.next_id("FB")

        return self.records.once("feedback", key, create)

    # --- helpers ---------------------------------------------------------------------------

    def _apply_restart(self, operation: InstanceOperation) -> None:
        account_id = self.records.operation_accounts[operation.operation_id]
        live = self.instance(account_id, operation.instance_id)
        live.history.append(restart_event(operation))
        if operation.status is OperationStatus.SUCCEEDED and live.fixture.restart_clears_errors:
            live.cleared = True
            live.status = InstanceStatus.RUNNING
        else:
            live.status = live.fixture.status

    def _ago(self, minutes: int) -> datetime:
        return self._loaded_at - timedelta(minutes=minutes)

    def _ticket(self, live: LiveCustomer, ticket: TicketFixture) -> Ticket:
        at = self._ago(ticket.minutes_ago)
        fields = ticket.model_dump(exclude={"minutes_ago"})
        return Ticket(account_id=live.account.account_id, created_at=at, updated_at=at, **fields)


def restart_event(operation: InstanceOperation) -> InstanceEvent:
    assert operation.finished_at is not None
    succeeded = operation.status is OperationStatus.SUCCEEDED
    return InstanceEvent(
        event_id=f"ev-{operation.operation_id}",
        instance_id=operation.instance_id,
        severity=EventSeverity.INFO if succeeded else EventSeverity.CRITICAL,
        kind="RESTART_FINISHED" if succeeded else "RESTART_FAILED",
        message="The requested restart finished." if succeeded else "The requested restart failed.",
        occurred_at=operation.finished_at,
    )


def _digits(phone: str) -> str:
    """The last ten digits, so a country code or spacing makes no difference."""
    return "".join(char for char in phone if char.isdigit())[-PHONE_DIGITS:]


def _period(period: UsagePeriod, today: date) -> tuple[date, date]:
    first = today.replace(day=1)
    if period is UsagePeriod.CURRENT_MONTH:
        return first, today
    last = first - timedelta(days=1)
    return last.replace(day=1), last
