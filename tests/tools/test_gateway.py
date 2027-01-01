"""Tool gateway pipeline: validate, readiness, timeout, error mapping, READ-only retries within
the deadline, response validation, evidence."""

from datetime import timedelta
from decimal import Decimal

import pytest
from structlog.testing import capture_logs

from engine.domain.clock import FrozenClock
from engine.graph.tools import TargetEnvironment
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope, Evidence, Failure, Success
from engine.tools.scoped import ScopedTools
from engine.tools.sdk import RawResponse
from tests.tools.toy import Slow, ToyConnector, item

SCOPE = CallScope(node_id="n1")


class RecordingSink:
    def __init__(self) -> None:
        self.records: list[Evidence] = []

    async def record(self, evidence: Evidence, scope: CallScope) -> None:
        self.records.append(evidence)


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


@pytest.fixture
def toy() -> ToyConnector:
    return ToyConnector()


@pytest.fixture
def sink() -> RecordingSink:
    return RecordingSink()


@pytest.fixture
def sleeps() -> Sleeps:
    return Sleeps()


@pytest.fixture
def gateway(
    toy: ToyConnector, frozen_clock: FrozenClock, sink: RecordingSink, sleeps: Sleeps
) -> ToolGateway:
    return ToolGateway(
        [toy], clock=frozen_clock, target=TargetEnvironment.LOCAL, evidence=sink, sleep=sleeps
    )


def transient(*, sent: bool | None = None) -> ToolError:
    return ToolError(ToolErrorCategory.TRANSIENT, message="boom", sent=sent)


async def test_success_returns_validated_value_with_provenance_and_evidence(
    gateway: ToolGateway, toy: ToyConnector, sink: RecordingSink, frozen_clock: FrozenClock
) -> None:
    toy.will("items.get", item())
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Success)
    assert result.data == {"item_id": "i-1", "price": Decimal("12.50"), "note": None}
    assert result.provenance.tool == "items.get"
    assert result.provenance.package == "acme"
    assert result.provenance.observed_at == frozen_clock.now()
    assert result.evidence.request == {"item_id": "i-1"}
    assert result.evidence.response == {"raw": True}
    assert result.evidence.attempts == 1
    assert sink.records == [result.evidence]


async def test_invalid_request_fails_without_calling(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    result = await gateway.call("items.get", {"item": "x"}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.INVALID_INPUT
    assert toy.calls == []


async def test_assumed_contract_runs_locally_but_not_in_uat(
    toy: ToyConnector, frozen_clock: FrozenClock
) -> None:
    uat = ToolGateway([toy], clock=frozen_clock, target=TargetEnvironment.UAT)
    result = await uat.call("items.list", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.NOT_READY
    assert toy.calls == []
    local = ToolGateway([toy], clock=frozen_clock, target=TargetEnvironment.LOCAL)
    toy.will("items.list", RawResponse(data=[{"item_id": "a", "price": "1"}]))
    assert isinstance(await local.call("items.list", {"item_id": "i-1"}, SCOPE), Success)


async def test_unknown_operation_is_not_ready(gateway: ToolGateway) -> None:
    result = await gateway.call("items.nope", {}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.NOT_READY


async def test_read_retries_transient_then_succeeds(
    gateway: ToolGateway, toy: ToyConnector, sleeps: Sleeps
) -> None:
    toy.will("items.get", transient(), transient(), item())
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Success)
    assert result.evidence.attempts == 3
    assert sleeps.delays == [0.1, 0.2]


async def test_read_gives_up_after_max_attempts(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will("items.get", transient(), transient(), transient())
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.TRANSIENT
    assert result.retryable
    assert toy.count("items.get") == 3


async def test_rate_limited_read_honours_retry_after(
    gateway: ToolGateway, toy: ToyConnector, sleeps: Sleeps
) -> None:
    limited = ToolError(ToolErrorCategory.RATE_LIMITED, retry_after_s=0.7)
    toy.will("items.get", limited, item())
    assert isinstance(await gateway.call("items.get", {"item_id": "i-1"}, SCOPE), Success)
    assert sleeps.delays == [0.7]


async def test_no_retry_when_the_backoff_would_pass_the_deadline(
    gateway: ToolGateway, toy: ToyConnector, frozen_clock: FrozenClock
) -> None:
    limited = ToolError(ToolErrorCategory.RATE_LIMITED, retry_after_s=5.0)
    toy.will("items.get", limited, item())
    scope = CallScope(deadline=frozen_clock.now() + timedelta(seconds=2))
    result = await gateway.call("items.get", {"item_id": "i-1"}, scope)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.RATE_LIMITED
    assert toy.count("items.get") == 1


async def test_business_failures_are_not_retried(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will(
        "items.get",
        ToolError(ToolErrorCategory.NOT_FOUND, business_reason="NOT_FOUND", message="none"),
    )
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert (result.category, result.business_reason) == (ToolErrorCategory.NOT_FOUND, "NOT_FOUND")
    assert not result.retryable
    assert toy.count("items.get") == 1


async def test_slow_read_times_out_as_transient(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will("items.get", Slow(1.0, item()), Slow(1.0, item()), Slow(1.0, item()))
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.TRANSIENT
    assert result.evidence.attempts == 3


async def test_write_timeout_is_unknown_outcome_and_never_retried(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    toy.will("items.create", Slow(1.0, item()))
    result = await gateway.call("items.create", {"item_id": "i-1", "quantity": 1}, SCOPE)
    assert isinstance(result, Failure)
    assert result.is_unknown_outcome
    assert toy.count("items.create") == 1


async def test_write_not_sent_is_a_plain_failure(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will("items.create", transient(sent=False))
    result = await gateway.call("items.create", {"item_id": "i-1", "quantity": 1}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.TRANSIENT


async def test_response_schema_mismatch(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will("items.get", RawResponse(data={"item_id": "i-1"}))
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.SCHEMA_MISMATCH


async def test_write_response_schema_mismatch_is_an_unknown_outcome(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    """The provider answered 2xx, so the write may have happened: never a plain failure."""
    toy.will("items.create", RawResponse(data={"unexpected": 1}, status_code=200))
    result = await gateway.call("items.create", {"item_id": "i-1", "quantity": 1}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.UNKNOWN_OUTCOME
    assert result.evidence.response == {"unexpected": 1}
    assert result.evidence.status_code == 200
    assert "schema" in result.message
    assert toy.count("items.create") == 1


async def test_a_reconcile_response_that_does_not_match_is_not_made_unknown_here(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    toy.will("items.find_created", RawResponse(data={"unexpected": 1}, status_code=200))
    result = await gateway.reconcile("items.create", {"item_id": "i-1", "quantity": 1}, SCOPE)
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.SCHEMA_MISMATCH


async def test_absent_is_unknown_omits_none_fields(gateway: ToolGateway, toy: ToyConnector) -> None:
    toy.will("items.describe", item())
    result = await gateway.call("items.describe", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Success)
    assert result.data == {"item_id": "i-1", "price": Decimal("12.50")}


async def test_reconcile_passes_the_idempotency_key(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    toy.will("items.find_created", item("i-9"))
    scope = CallScope(idempotency_key="t:k1")
    result = await gateway.reconcile("items.create", {"item_id": "i-9", "quantity": 1}, scope)
    assert isinstance(result, Success)
    assert toy.calls[0][2].idempotency_key == "t:k1"


async def test_failures_leave_evidence(
    gateway: ToolGateway, toy: ToyConnector, sink: RecordingSink
) -> None:
    toy.will("items.get", ToolError(ToolErrorCategory.AUTH, evidence={"e": 1}, status_code=401))
    result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)
    assert isinstance(result, Failure)
    assert sink.records == [result.evidence]
    assert result.evidence.category is ToolErrorCategory.AUTH
    assert result.evidence.status_code == 401


async def test_scoped_tools_refuse_undeclared_operations(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    scoped = ScopedTools(gateway, tools=frozenset({"items.list"}), scope=SCOPE)
    result = await scoped.call("items.get", {"item_id": "i-1"})
    assert isinstance(result, Failure)
    assert result.category is ToolErrorCategory.NOT_READY
    assert toy.calls == []


def test_duplicate_operation_names_are_rejected(frozen_clock: FrozenClock) -> None:
    with pytest.raises(ValueError, match="registered twice"):
        ToolGateway(
            [ToyConnector(), ToyConnector()], clock=frozen_clock, target=TargetEnvironment.LOCAL
        )


@pytest.mark.parametrize(
    ("reason", "logged"), [("NOT_FOUND", False), ("DISCONTINUED", False), ("RECALLED", True)]
)
async def test_an_undeclared_business_reason_is_logged_not_refused(
    gateway: ToolGateway, toy: ToyConnector, reason: str, logged: bool
) -> None:
    """The graph still sees the reason; the log makes declaration drift visible."""
    toy.will("items.get", ToolError(ToolErrorCategory.BUSINESS_REJECTION, business_reason=reason))

    with capture_logs() as logs:
        result = await gateway.call("items.get", {"item_id": "i-1"}, SCOPE)

    assert isinstance(result, Failure)
    assert result.business_reason == reason
    drift = [log for log in logs if log["event"] == "tool.undeclared_business_error"]
    assert bool(drift) is logged
    if logged:
        assert (drift[0]["tool"], drift[0]["business_reason"]) == ("items.get", reason)


async def test_an_operation_without_declarations_is_not_checked(
    gateway: ToolGateway, toy: ToyConnector
) -> None:
    toy.will("items.list", ToolError(ToolErrorCategory.NOT_FOUND, business_reason="ANYTHING"))

    with capture_logs() as logs:
        await gateway.call("items.list", {"item_id": "i-1"}, SCOPE)

    assert not [log for log in logs if log["event"] == "tool.undeclared_business_error"]
