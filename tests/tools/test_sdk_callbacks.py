"""A write declares the status updates it starts (`callbacks`); the SDK checks the
declaration, the catalog carries it to `ToolSignature`, and `ScopedTools` hands it to the
`ACT` executor."""

import pytest
from pydantic import BaseModel, ConfigDict

from engine.domain.clock import FrozenClock
from engine.graph.tools import Callback, OpClass, TargetEnvironment
from engine.tools.catalog import tool_signature
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import Connector, OperationContext, OperationOutcome, OperationSpec, operation


class OpenRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str


class Receipt(BaseModel):
    ref: str


class Opened(BaseModel):
    ticket_no: str
    receipt: Receipt | None = None


UPDATES = Callback(source="ticket_updates", reference="ticket_no")


def spec(**fields: object) -> OperationSpec:
    base: dict[str, object] = {
        "name": "tickets.open",
        "op_class": OpClass.WRITE_IDEMPOTENT,
        "request": OpenRequest,
        "response": Opened,
    }
    return OperationSpec(**{**base, **fields})  # type: ignore[arg-type]


class Tickets(Connector):
    package = "acme"

    @operation(
        "tickets.open",
        op_class=OpClass.WRITE_IDEMPOTENT,
        request=OpenRequest,
        response=Opened,
        callbacks=[UPDATES],
    )
    async def open(self, request: OpenRequest, context: OperationContext) -> OperationOutcome:
        raise NotImplementedError

    @operation("tickets.get", op_class=OpClass.READ, request=OpenRequest, response=Opened)
    async def get(self, request: OpenRequest, context: OperationContext) -> OperationOutcome:
        raise NotImplementedError


def test_callbacks_travel_from_the_operation_to_the_signature() -> None:
    (declared,) = (s for s in Tickets.operation_specs() if s.name == "tickets.open")
    assert declared.callbacks == (UPDATES,)
    assert tool_signature(declared, "acme").callbacks == (UPDATES,)
    assert tool_signature(spec(), "acme").callbacks == ()


def test_a_reference_may_name_a_nested_field() -> None:
    nested = Callback(source="receipts", reference="receipt.ref")
    assert spec(callbacks=(nested,)).callbacks == (nested,)
    assert nested.path == ("receipt", "ref")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"op_class": OpClass.READ, "callbacks": (UPDATES,)}, "only a write declares callbacks"),
        ({"callbacks": (Callback("x", "missing"),)}, "is not a field of the response"),
        ({"callbacks": (Callback("x", "ticket_no.deeper"),)}, "is not a field of the response"),
        ({"response": None, "callbacks": (UPDATES,)}, "is not a field of the response"),
        ({"callbacks": (UPDATES, Callback("ticket_updates", "receipt.ref"))}, "one source"),
    ],
)
def test_bad_declarations_are_refused(fields: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        spec(**fields)


@pytest.mark.parametrize(
    ("source", "reference", "message"),
    [("", "ref", "names its event source"), (" s", "ref", "names its event source"),
     ("s", "a..b", "not a field path"),
     ("s", "result-no", "not a field path")],
)  # fmt: skip
def test_a_callback_needs_a_source_and_a_field_path(
    source: str, reference: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        Callback(source=source, reference=reference)


def test_scoped_tools_hand_the_declaration_to_the_executor(frozen_clock: FrozenClock) -> None:
    gateway = ToolGateway([Tickets()], clock=frozen_clock, target=TargetEnvironment.LOCAL)
    scoped = ScopedTools(gateway, tools=frozenset({"tickets.open"}), scope=CallScope())
    assert scoped.callbacks("tickets.open") == (UPDATES,)
    assert scoped.callbacks("tickets.get") == ()
    assert scoped.callbacks("nobody.knows") == ()
