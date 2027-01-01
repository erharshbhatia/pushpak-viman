"""The eval fixture connector (package `evalfx`): reads the eval graphs call, with
nothing behind them but fixed answers and a count of how often each operation really ran.

Tenant-neutral on purpose: the orchestrator is measured on engine contracts, not on a
tenant's workflows. The count is what "a read reused within one turn" checks: a
read answered from the turn memo never reaches the connector.

Use the hook on the CLI with
`rengine graph validate <dir> -x simulator.evals.fixture_connector:install`.
"""

from collections import Counter
from typing import ClassVar

from pydantic import BaseModel

from engine.graph.extensions import GraphExtensions
from engine.graph.tools import OpClass
from engine.graph.vocabulary import VocabularyEntry
from engine.tools.catalog import register_connector
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import (
    Connector,
    Freshness,
    OperationContext,
    OperationOutcome,
    RawResponse,
    operation,
)

UNKNOWN_REQUEST = "000000"
"""A request reference the lookup reports as not found."""

CUSTOMER_SCHEME = "evalacct"
"""The scheme of the eval account reference (`evalacct:<8 digits>`) that `ev_pay_acct`
confirms through `engine.contact.link_customer`; `account_ref` holds the bare id."""

VOCABULARY = (
    VocabularyEntry(
        name="account_ref",
        type="string",
        description="the customer's 8-digit account number",
        pii=True,
        holds_confirmed_customer=True,
        customer_scheme=CUSTOMER_SCHEME,
    ),
    VocabularyEntry(
        name="period",
        type="string",
        description="the month the customer means, in their own words (e.g. 'October 2026')",
    ),
)
"""The start-input names the `declared/` graphs accept and offer."""


class RequestRef(BaseModel):
    ref: str


class RequestState(BaseModel):
    ref: str
    state: str


class RecordKey(BaseModel):
    key: str


class RecordView(BaseModel):
    key: str
    label: str


class LiveAmount(BaseModel):
    key: str
    amount: int


class DocumentRequest(BaseModel):
    kind: str


class DocumentView(BaseModel):
    kind: str
    link: str


class PaymentRequest(BaseModel):
    method: str


class PaymentDone(BaseModel):
    reference: str


class RegistrationRequest(BaseModel):
    key: str


class Registration(BaseModel):
    reference: str


class EvalFixtureConnector(Connector):
    package: ClassVar[str] = "evalfx"

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        """Operation name → calls that reached this connector."""

    @operation(
        "evalfx.lookup_request",
        op_class=OpClass.READ,
        request=RequestRef,
        response=RequestState,
        freshness=Freshness.NEAR,
        business_errors=["NOT_FOUND"],
    )
    async def lookup_request(self, request: RequestRef, _: OperationContext) -> OperationOutcome:
        self.calls["evalfx.lookup_request"] += 1
        if request.ref == UNKNOWN_REQUEST:
            return ToolError(ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND")
        return RawResponse(data=RequestState(ref=request.ref, state="IN_PROGRESS"))

    @operation(
        "evalfx.lookup_record",
        op_class=OpClass.READ,
        request=RecordKey,
        response=RecordView,
        freshness=Freshness.NEAR,
    )
    async def lookup_record(self, request: RecordKey, _: OperationContext) -> OperationOutcome:
        self.calls["evalfx.lookup_record"] += 1
        return RawResponse(data=RecordView(key=request.key, label=f"record {request.key}"))

    @operation(
        "evalfx.live_amount",
        op_class=OpClass.READ,
        request=RecordKey,
        response=LiveAmount,
        freshness=Freshness.REALTIME,
    )
    async def live_amount(self, request: RecordKey, _: OperationContext) -> OperationOutcome:
        self.calls["evalfx.live_amount"] += 1
        return RawResponse(data=LiveAmount(key=request.key, amount=500))

    @operation(
        "evalfx.prepare_document",
        op_class=OpClass.READ,
        request=DocumentRequest,
        response=DocumentView,
        freshness=Freshness.NONE,
        business_errors=["NOT_AVAILABLE"],
    )
    async def prepare_document(
        self, request: DocumentRequest, _: OperationContext
    ) -> OperationOutcome:
        """Always fails: the eval needs an objective whose run ends failed."""
        self.calls["evalfx.prepare_document"] += 1
        return ToolError(ToolErrorCategory.BUSINESS_REJECTION, business_reason="NOT_AVAILABLE")

    @operation(
        "evalfx.make_payment",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=PaymentRequest,
        response=PaymentDone,
        freshness=Freshness.NONE,
    )
    async def make_payment(self, request: PaymentRequest, _: OperationContext) -> OperationOutcome:
        """A write behind a confirmation, so the payment's `CONFIRM` gates a write (V009) and
        the partial-"yes" rule applies to it."""
        self.calls["evalfx.make_payment"] += 1
        return RawResponse(data=PaymentDone(reference=f"pay-{request.method.lower()}"))

    @operation(
        "evalfx.register_service",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=RegistrationRequest,
        response=Registration,
        freshness=Freshness.NONE,
    )
    async def register_service(
        self, request: RegistrationRequest, _: OperationContext
    ) -> OperationOutcome:
        """A second write behind a confirmation: two requests that
        each need a confirmed write open one confirmation at a time."""
        self.calls["evalfx.register_service"] += 1
        return RawResponse(data=Registration(reference=f"reg-{request.key}"))


def install(ext: GraphExtensions) -> None:
    """Graph extension hook: the `evalfx.*` tool signatures and types, and the vocabulary."""
    install_tools(ext)
    for entry in VOCABULARY:
        ext.vocabulary.register(entry)


def install_tools(ext: GraphExtensions) -> None:
    """Graph extension hook without the vocabulary, for a tenant world: the
    tenant's hook registers its own entry holding the confirmed customer, and at most one entry
    holds it; the `declared/` graphs that use this vocabulary are not loaded there."""
    register_connector(ext, EvalFixtureConnector)
