"""The operations graphs may use, answered by the in-process backend."""

from collections.abc import Callable
from typing import Any, ClassVar, Final

from pydantic import BaseModel

from engine.graph.tools import Callback, OpClass
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import (
    Connector,
    Freshness,
    OperationContext,
    OperationOutcome,
    RawResponse,
    assumed_contract,
    operation,
)
from tests.reserve.backend import RENEWAL, ReserveBackend, WriteCall, fault_error
from tests.reserve.models import (
    Account,
    AccountLookup,
    DueReservation,
    FeedbackSave,
    FeedbackSaved,
    OfAccount,
    PhoneLookup,
    Quote,
    QuoteRequest,
    RenewalCreate,
    RenewalLookup,
    RenewalRequest,
    RenewalStatus,
    Ticket,
    TicketCreate,
    UtilisationReport,
    UtilisationRequest,
)

LOST_REPLY: Final = "lost_reply"
"""A fault of a write: it happens, and its answer never arrives."""


class ReserveConnector(Connector):
    package: ClassVar[str] = "reserve"

    def __init__(self, backend: ReserveBackend) -> None:
        self.backend = backend

    # --- reads -----------------------------------------------------------------------------

    @operation(
        "accounts.find_by_phone",
        op_class=OpClass.READ,
        request=PhoneLookup,
        response=list[Account],
        freshness=Freshness.SLOW,
        title="Find accounts by phone",
        description="The accounts registered with this phone number.",
        group="Accounts",
        identity_inputs=("phone",),
    )
    async def find_by_phone(
        self, request: PhoneLookup, context: OperationContext
    ) -> OperationOutcome:
        return self._read(
            "accounts.find_by_phone",
            request,
            lambda: [_json(row) for row in self.backend.accounts_of(request.phone)],
        )

    @operation(
        "accounts.get",
        op_class=OpClass.READ,
        request=AccountLookup,
        response=Account,
        freshness=Freshness.SLOW,
        title="Get an account",
        description="One account by its account ID.",
        group="Accounts",
        identity_inputs=("account_id",),
        business_errors=("NOT_FOUND",),
        business_error_labels={"NOT_FOUND": "There is no such account"},
    )
    async def get_account(
        self, request: AccountLookup, context: OperationContext
    ) -> OperationOutcome:
        found = self.backend.account(request.account_id)
        answer = self._read("accounts.get", request, lambda: _json(found) if found else None)
        if found is None:
            return ToolError(
                ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND", message="no such account"
            )
        return answer

    @operation(
        "reservations.list_due",
        op_class=OpClass.READ,
        request=OfAccount,
        response=list[DueReservation],
        freshness=Freshness.REALTIME,
        title="List reservations due for renewal",
        description="The reservations of an account that end soon.",
        group="Reservations",
        identity_inputs=("account_id",),
    )
    async def list_due(self, request: OfAccount, context: OperationContext) -> OperationOutcome:
        return self._read(
            "reservations.list_due",
            request,
            lambda: [_json(row.reservation) for row in self.backend.due(request.account_id)],
        )

    @operation(
        "reservations.get_quote",
        op_class=OpClass.READ,
        request=QuoteRequest,
        response=Quote,
        freshness=Freshness.REALTIME,
        title="Get a quote",
        description="Today's price of renewing a reservation, or of a number of GPU hours.",
        group="Reservations",
        identity_inputs=("account_id",),
    )
    async def get_quote(self, request: QuoteRequest, context: OperationContext) -> OperationOutcome:
        return self._read(
            "reservations.get_quote",
            request,
            lambda: _json(
                self.backend.quote(request.account_id, request.reservation_id, request.hours)
            ),
        )

    @operation(
        "renewals.get_status",
        op_class=OpClass.READ,
        request=RenewalLookup,
        response=RenewalStatus,
        freshness=Freshness.REALTIME,
        title="Check a renewal request",
        description="Where a renewal request stands now.",
        group="Renewals",
        identity_inputs=("request_id",),
        business_errors=("NOT_FOUND",),
    )
    async def get_status(
        self, request: RenewalLookup, context: OperationContext
    ) -> OperationOutcome:
        renewal = self.backend.renewal(request.request_id)
        if renewal is None:
            return ToolError(
                ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND", message="no such request"
            )
        return self._read(
            "renewals.get_status",
            request,
            lambda: _json(
                RenewalStatus(
                    request_id=renewal.request_id, status=renewal.status, price=renewal.price
                )
            ),
        )

    @operation(
        "tickets.list",
        op_class=OpClass.READ,
        request=OfAccount,
        response=list[Ticket],
        freshness=Freshness.NEAR,
        title="List support tickets",
        description="The support tickets of an account.",
        group="Support",
        identity_inputs=("account_id",),
    )
    async def list_tickets(self, request: OfAccount, context: OperationContext) -> OperationOutcome:
        return self._read(
            "tickets.list",
            request,
            lambda: [_json(row) for row in self.backend.tickets_of(request.account_id)],
        )

    @operation(
        "reports.get_utilisation",
        op_class=OpClass.READ,
        request=UtilisationRequest,
        response=UtilisationReport,
        freshness=Freshness.NEAR,
        readiness=assumed_contract(),
        title="Get a utilisation report",
        description="How busy the reserved GPUs were. The provider has not confirmed this API.",
        group="Reports",
        identity_inputs=("account_id",),
    )
    async def get_utilisation(
        self, request: UtilisationRequest, context: OperationContext
    ) -> OperationOutcome:
        return self._read("reports.get_utilisation", request, lambda: {"average_percent": "62.5"})

    # --- writes ----------------------------------------------------------------------------

    @operation(
        "renewals.create",
        op_class=OpClass.WRITE_RECONCILABLE,
        request=RenewalCreate,
        response=RenewalRequest,
        reconcile="reconcile_renewal",
        title="Request a renewal",
        description="Sends the customer's approver a request to renew a reservation.",
        group="Renewals",
        identity_inputs=("account_id", "reservation_id"),
        business_errors=("ALREADY_RENEWED", "NOT_FOUND"),
        business_error_labels={"ALREADY_RENEWED": "This reservation is already renewed"},
        callbacks=(Callback(RENEWAL, "request_id"),),
    )
    async def create_renewal(
        self, request: RenewalCreate, context: OperationContext
    ) -> OperationOutcome:
        return self._write(
            "renewals.create",
            request,
            context,
            lambda key: _json(self.backend.create_renewal(request, key).answer()),
        )

    async def reconcile_renewal(
        self, request: RenewalCreate, context: OperationContext
    ) -> OperationOutcome:
        """The request made under this key, or `NOT_FOUND` when none was."""
        assert context.idempotency_key is not None
        found = self.backend.renewal_by_key(context.idempotency_key)
        if found is None:
            return ToolError(ToolErrorCategory.NOT_FOUND, message="no request under this key")
        return RawResponse(_json(found.answer()))

    @operation(
        "tickets.create",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=TicketCreate,
        response=Ticket,
        title="Open a support ticket",
        description="Opens one ticket with the support team.",
        group="Support",
        identity_inputs=("account_id", "category"),
    )
    async def create_ticket(
        self, request: TicketCreate, context: OperationContext
    ) -> OperationOutcome:
        return self._write(
            "tickets.create",
            request,
            context,
            lambda key: _json(self.backend.create_ticket(request, key)),
        )

    @operation(
        "feedback.save",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=FeedbackSave,
        response=FeedbackSaved,
        title="Save feedback",
        description="Stores the customer's rating and comment.",
        group="Support",
    )
    async def save_feedback(
        self, request: FeedbackSave, context: OperationContext
    ) -> OperationOutcome:
        def save(key: str) -> object:
            self.backend.feedback.setdefault(key, request)
            return {"saved": True}

        return self._write("feedback.save", request, context, save)

    # --- shared ----------------------------------------------------------------------------

    def _read(
        self, tool: str, request: BaseModel, answer: Callable[[], object]
    ) -> OperationOutcome:
        self.backend.calls.append((tool, request))
        fault = self.backend.take_fault(tool)
        return fault_error(fault) if fault is not None else RawResponse(answer())

    def _write(
        self,
        tool: str,
        request: BaseModel,
        context: OperationContext,
        apply: Callable[[str], object],
    ) -> OperationOutcome:
        assert context.idempotency_key is not None, f"{tool} was called without a key"
        self.backend.calls.append((tool, request))
        conversation = context.conversation_id
        self.backend.writes.append(
            WriteCall(
                tool=tool,
                request=request,
                key=context.idempotency_key,
                conversation_id=str(conversation) if conversation is not None else None,
            )
        )
        fault = self.backend.take_fault(tool)
        if fault is not None and fault != LOST_REPLY:
            return fault_error(fault)
        result = apply(context.idempotency_key)
        return fault_error("timeout") if fault == LOST_REPLY else RawResponse(result)


def _json(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")
