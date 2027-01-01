"""Tracing: the Langfuse adapter against an in-memory exporter, the no-op default,
the model decorators, and exception safety."""

import itertools
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel

from engine.bootstrap import build_tracer
from engine.models.port import (
    AgentBudget,
    AgentFailure,
    ModelCallScope,
    ModelFailure,
    ModelFailureKind,
    ModelPurpose,
    ModelSuccess,
    StructuredRequest,
    TextPart,
    Usage,
)
from engine.models.tiers import Tier
from engine.models.traced import TracingModelClient, usage_details
from engine.observability.langfuse_tracer import (
    LangfuseConfig,
    LangfuseTracer,
    build_langfuse_client,
)
from engine.observability.masking import mask_text, mask_value, user_id_for
from engine.observability.tracing import NoOpTracer, SpanHandle, SpanKind, SpanSpec
from engine.settings import TracingSettings

_keys = itertools.count()


class Reply(BaseModel):
    text: str


def make_tracer(**overrides: object) -> tuple[LangfuseTracer, InMemorySpanExporter]:
    # The SDK keeps one client per public key, so each test gets its own.
    # Masking is on by default; most tests read the text as it was sent.
    config = LangfuseConfig(
        public_key=f"pk-test-{next(_keys)}",
        secret_key="sk-test",
        host="http://127.0.0.1:9",
        **{"mask_identifiers": False, **overrides},  # type: ignore[arg-type]
    )
    exporter = InMemorySpanExporter()
    client = build_langfuse_client(config, span_exporter=exporter)
    return LangfuseTracer(client, config), exporter


def finished(tracer: LangfuseTracer, exporter: InMemorySpanExporter) -> list[ReadableSpan]:
    tracer._client.flush()
    return list(exporter.get_finished_spans())


def attrs(span: ReadableSpan) -> dict[str, object]:
    return dict(span.attributes or {})


def by_name(spans: list[ReadableSpan], name: str) -> ReadableSpan:
    return next(span for span in spans if span.name == name)


def turn_spec(**overrides: object) -> SpanSpec:
    fields: dict[str, object] = {
        "kind": SpanKind.TURN,
        "name": "turn",
        "trace_key": "turn-1",
        "session_id": "conv-1",
        "user_key": "+445550000001",
        "tags": ("channel:cli", "graph:g@1"),
        "input": "my number is 5550123456",
    }
    fields.update(overrides)
    return SpanSpec(**fields)  # type: ignore[arg-type]


def test_turn_visit_generation_nest_in_one_trace_with_session_user_and_tags() -> None:
    tracer, exporter = make_tracer()
    visit_spec = SpanSpec(kind=SpanKind.VISIT, name="Ask", metadata={"node_id": "ask"})
    generation_spec = SpanSpec(kind=SpanKind.GENERATION, name="EXTRACT", model="m")
    with tracer.span(turn_spec()), tracer.span(visit_spec), tracer.span(generation_spec) as call:
        call.update(output="x", usage={"input": 3, "output": 2})
    spans = finished(tracer, exporter)

    turn, visit, generation_span = (by_name(spans, n) for n in ("turn", "Ask", "EXTRACT"))
    assert len({span.context.trace_id for span in spans}) == 1
    assert visit.parent is not None
    assert visit.parent.span_id == turn.context.span_id
    assert generation_span.parent is not None
    assert generation_span.parent.span_id == visit.context.span_id
    root = attrs(turn)
    assert root["session.id"] == "conv-1"
    assert root["user.id"] == "+445550000001"
    assert set(root["langfuse.trace.tags"]) == {"channel:cli", "graph:g@1"}  # type: ignore[call-overload]
    assert attrs(visit)["langfuse.observation.metadata.node_id"] == "ask"
    assert attrs(generation_span)["langfuse.observation.type"] == "generation"
    assert "input" in str(attrs(generation_span)["langfuse.observation.usage_details"])


def test_same_trace_key_lands_in_the_same_trace() -> None:
    tracer, exporter = make_tracer()
    for _ in range(2):
        with tracer.span(turn_spec()):
            pass
    first, second = finished(tracer, exporter)
    assert first.context.trace_id == second.context.trace_id


def test_content_is_sent_by_default() -> None:
    tracer, exporter = make_tracer()
    with tracer.span(turn_spec()) as span:
        span.update(output="reply text")
    root = attrs(finished(tracer, exporter)[0])
    assert root["langfuse.observation.input"] == "my number is 5550123456"
    assert root["langfuse.observation.output"] == "reply text"


def test_capture_content_off_drops_text() -> None:
    tracer, exporter = make_tracer(capture_content=False)
    with tracer.span(turn_spec()) as span:
        span.update(output="reply text")
    root = attrs(finished(tracer, exporter)[0])
    assert "langfuse.observation.input" not in root
    assert "langfuse.observation.output" not in root


def test_mask_identifiers_masks_text_and_hashes_the_user() -> None:
    tracer, exporter = make_tracer(mask_identifiers=True, user_hash_salt="salt")
    with tracer.span(turn_spec()) as span:
        span.update(output="call +44 55501 23456")
    root = attrs(finished(tracer, exporter)[0])
    assert root["langfuse.observation.input"] == "my number is [PHONE]"
    assert root["langfuse.observation.output"] == "call [PHONE]"
    assert root["user.id"] == user_id_for("+445550000001", salt="salt", mask=True)
    assert "5550123456" not in str(root)


def test_sample_rate_zero_exports_nothing() -> None:
    tracer, exporter = make_tracer(sample_rate=0.0)
    with tracer.span(turn_spec()):
        pass
    assert finished(tracer, exporter) == []


def test_body_exception_marks_the_span_failed_and_propagates() -> None:
    tracer, exporter = make_tracer()
    with pytest.raises(ValueError, match="boom"), tracer.span(turn_spec()):
        raise ValueError("boom")
    root = attrs(finished(tracer, exporter)[0])
    assert root["langfuse.observation.level"] == "ERROR"
    assert root["langfuse.observation.status_message"] == "ValueError: boom"


def test_sdk_failures_never_reach_the_caller() -> None:
    tracer, _ = make_tracer()

    def broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("sdk down")

    tracer._client.start_as_current_observation = broken  # type: ignore[method-assign,assignment]
    ran = False
    with tracer.span(turn_spec()) as span:
        span.update(output="still fine")
        ran = True
    assert ran


async def test_aclose_swallows_flush_errors() -> None:
    tracer, _ = make_tracer()

    def broken() -> None:
        raise RuntimeError("flush down")

    tracer._client.flush = broken  # type: ignore[method-assign]
    await tracer.aclose()


def test_noop_tracer_is_transparent() -> None:
    tracer = NoOpTracer()

    def run() -> None:
        with tracer.span(turn_spec()) as span:
            span.update(output="x", error="y")
            raise KeyError("k")

    with pytest.raises(KeyError):
        run()


def test_build_tracer_is_off_unless_enabled_with_both_keys() -> None:
    assert isinstance(build_tracer(TracingSettings()), NoOpTracer)
    assert isinstance(build_tracer(TracingSettings(enabled=True)), NoOpTracer)
    only_public = TracingSettings(enabled=True, public_key="pk")  # type: ignore[arg-type]
    assert isinstance(build_tracer(only_public), NoOpTracer)
    full = TracingSettings(
        enabled=True,
        public_key="pk-build",  # type: ignore[arg-type]
        secret_key="sk",  # type: ignore[arg-type]
        host="http://127.0.0.1:9",
    )
    assert isinstance(build_tracer(full), LangfuseTracer)


def test_tracing_defaults() -> None:
    settings = TracingSettings()
    assert (settings.enabled, settings.sample_rate) == (False, 1.0)
    assert (settings.capture_content, settings.mask_identifiers) == (True, True)


def test_masking_helpers() -> None:
    assert mask_text("ring +44 55501 23456 now") == "ring [PHONE] now"
    assert mask_text("order 12 of 1500") == "order 12 of 1500"
    assert user_id_for("u", salt="s", mask=False) == "u"
    assert user_id_for("u", salt="s", mask=True) != "u"


# --- model decorators -----------------------------------------------------------------------


@dataclass
class FakeHandle:
    updates: list[dict[str, object]] = field(default_factory=list)

    def update(self, **kwargs: object) -> None:
        self.updates.append(kwargs)


class FakeTracer:
    def __init__(self) -> None:
        self.specs: list[SpanSpec] = []
        self.handle = FakeHandle()

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        self.specs.append(spec)
        yield self.handle

    async def aclose(self) -> None:
        return None


class FakeClient:
    capabilities = None

    def __init__(self, result: object) -> None:
        self.result = result

    async def structured(self, req: StructuredRequest[Reply]) -> object:
        return self.result


def structured_request() -> StructuredRequest[Reply]:
    return StructuredRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Reply,
        instructions="be brief",
        context=[TextPart("hello")],
        scope=ModelCallScope(
            tenant_id="t",
            purpose=ModelPurpose.EXTRACT,
            prompt_ref="g@1:p",
            conversation_id=None,
            traversal_id=__import__("uuid").uuid4(),
            visit_seq=2,
        ),
    )


async def test_model_decorator_traces_a_success_and_returns_it_unchanged() -> None:
    success = ModelSuccess(
        value=Reply(text="hi"),
        usage=Usage(input_tokens=5, output_tokens=2, cached_tokens=1),
        model_id="gemini-x",
        finish_reason="STOP",
    )
    tracer = FakeTracer()
    client = TracingModelClient(FakeClient(success), tracer)  # type: ignore[arg-type]

    assert await client.structured(structured_request()) is success
    spec = tracer.specs[0]
    assert (spec.kind, spec.name) == (SpanKind.GENERATION, "EXTRACT")
    assert spec.input == "be brief\n\nhello"
    assert spec.metadata["prompt_ref"] == "g@1:p"
    update = tracer.handle.updates[0]
    assert update["model"] == "gemini-x"
    assert update["usage"] == {"input": 4, "input_cached_tokens": 1, "output": 2, "total": 7}


async def test_model_decorator_marks_a_failure_value_as_an_error() -> None:
    failure = ModelFailure(kind=ModelFailureKind.TIMEOUT, detail="slow")
    tracer = FakeTracer()
    client = TracingModelClient(FakeClient(failure), tracer)  # type: ignore[arg-type]

    assert await client.structured(structured_request()) is failure
    assert tracer.handle.updates[0]["error"] == "TIMEOUT"
    assert tracer.handle.updates[0]["error_detail"] == "slow"


async def test_model_decorator_lets_inner_exceptions_through() -> None:
    class Raising:
        async def structured(self, req: object) -> object:
            raise RuntimeError("not configured")

    client = TracingModelClient(Raising(), FakeTracer())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="not configured"):
        await client.structured(structured_request())


def test_usage_details_drops_zero_counters() -> None:
    assert usage_details(Usage()) == {}
    assert callable(AgentBudget)  # imported for the agent-runner suite
    assert callable(AgentFailure)


# --- tool spans and tenant tag --------------------------------------------------------------


def test_root_spans_carry_the_tenant_tag_and_tools_are_tool_observations() -> None:
    tracer, exporter = make_tracer(tenant_id="acme")
    with tracer.span(turn_spec()), tracer.span(SpanSpec(kind=SpanKind.TOOL, name="lookup")):
        pass
    spans = finished(tracer, exporter)
    assert "tenant:acme" in by_name(spans, "turn").attributes["langfuse.trace.tags"]  # type: ignore[index,operator]
    assert attrs(by_name(spans, "lookup"))["langfuse.observation.type"] == "tool"


def test_blank_keys_leave_tracing_off() -> None:
    blank = TracingSettings(enabled=True, public_key="", secret_key="")  # type: ignore[arg-type]
    assert not blank.active
    assert isinstance(build_tracer(blank), NoOpTracer)


class ToolInner:
    tools = frozenset({"lookup"})

    def __init__(self, result: object) -> None:
        self.result = result

    async def call(self, name: str, request: object, *, deadline: object = None) -> object:
        return self.result


async def test_tool_decorator_traces_a_read_and_returns_it_unchanged() -> None:
    from datetime import UTC, datetime

    from engine.tools.errors import ToolErrorCategory
    from engine.tools.results import Evidence, Failure
    from engine.tools.traced import TracingToolGateway

    now = datetime.now(UTC)
    evidence = Evidence(
        tool="lookup",
        package="p",
        request={},
        response=None,
        status_code=503,
        attempts=3,
        started_at=now,
        finished_at=now,
        category=ToolErrorCategory.TRANSIENT,
    )
    failure = Failure(
        category=ToolErrorCategory.TRANSIENT,
        business_reason=None,
        retryable=True,
        message="down",
        evidence=evidence,
    )
    tracer = FakeTracer()
    gateway = TracingToolGateway(ToolInner(failure), tracer)  # type: ignore[arg-type]

    assert await gateway.call("lookup", {}) is failure
    assert gateway.tools == frozenset({"lookup"})
    assert (tracer.specs[0].kind, tracer.specs[0].name) == (SpanKind.TOOL, "lookup")
    assert tracer.handle.updates[0]["error"] == "TRANSIENT"
    assert tracer.handle.updates[0]["error_detail"] is None
    assert tracer.handle.updates[0]["metadata"] == {"attempts": 3}


async def test_agent_toolset_decorator_traces_each_agent_tool_call() -> None:
    from engine.models.toolset import AgentToolFailure
    from engine.models.traced import TracingAgentToolset

    failure = AgentToolFailure(code="NOT_FOUND", message="no such invoice")

    class Toolset:
        def specs(self) -> list[object]:
            return []

        async def call(self, name: str, args: BaseModel) -> object:
            return failure

    tracer = FakeTracer()
    tools = TracingAgentToolset(Toolset(), tracer)  # type: ignore[arg-type]

    assert await tools.call("invoices", Reply(text="q")) is failure
    assert tracer.specs[0].input == '{"text":"q"}'
    assert tracer.handle.updates[0]["error"] == "NOT_FOUND"
    assert tracer.handle.updates[0]["error_detail"] == "no such invoice"


# --- error signal, privacy and token usage ---------------------------------------------------


def test_capture_content_off_sends_only_the_error_type() -> None:
    tracer, exporter = make_tracer(capture_content=False)
    spec = turn_spec(user_key=None)
    with pytest.raises(ValueError, match="5550123456"), tracer.span(spec):
        raise ValueError("no invoice for 5550123456")
    with tracer.span(SpanSpec(kind=SpanKind.TOOL, name="lookup")) as span:
        span.update(error="BUSINESS", error_detail="customer asha@example.com is blocked")
    spans = finished(tracer, exporter)

    turn, tool = by_name(spans, "turn"), by_name(spans, "lookup")
    assert attrs(turn)["langfuse.observation.level"] == "ERROR"
    assert attrs(turn)["langfuse.observation.status_message"] == "ValueError"
    assert attrs(tool)["langfuse.observation.status_message"] == "BUSINESS"
    assert "5550123456" not in str(attrs(turn))
    assert "5550123456" not in str([dict(event.attributes or {}) for event in turn.events])
    assert "asha@example.com" not in str(attrs(tool))


def test_error_detail_is_masked_when_masking_is_on() -> None:
    tracer, exporter = make_tracer(mask_identifiers=True, user_hash_salt="salt")
    with tracer.span(SpanSpec(kind=SpanKind.TOOL, name="lookup")) as span:
        span.update(error="BUSINESS", error_detail="no invoice for 5550123456")
    tool = attrs(finished(tracer, exporter)[0])
    assert tool["langfuse.observation.status_message"] == "BUSINESS: no invoice for [PHONE]"


def test_an_error_without_detail_is_the_category_alone() -> None:
    tracer, exporter = make_tracer()
    with tracer.span(SpanSpec(kind=SpanKind.TOOL, name="lookup")) as span:
        span.update(error="TRANSIENT")
    tool = attrs(finished(tracer, exporter)[0])
    assert tool["langfuse.observation.level"] == "ERROR"
    assert tool["langfuse.observation.status_message"] == "TRANSIENT"


def test_masking_covers_email_addresses() -> None:
    assert mask_text("mail asha.rao+invoices@example.co.uk today") == "mail [EMAIL] today"
    assert mask_text("a@b") == "a@b"  # no domain dot: not an address
    assert mask_text("ring 5550123456 or x@y.org") == "ring [PHONE] or [EMAIL]"


def test_mask_value_masks_strings_and_keeps_ids_and_other_types() -> None:
    assert mask_value("reach me on 5550123456") == "reach me on [PHONE]"
    # All-digit groups would match the number patterns; our own ids must stay joinable.
    uuid = "12345678-1234-5678-1234-567812345678"
    assert mask_value(uuid) == uuid
    assert mask_value(1234567890) == 1234567890
    assert mask_value(None) is None
    assert mask_value(True) is True


def test_mask_value_keeps_every_uuid_inside_a_longer_value() -> None:
    timer = "3f2a1b4c-1234-5678-9abc-0123456789ab"
    task = "12345678-1234-5678-1234-567812345678"
    assert mask_value(f"timer:{timer}") == f"timer:{timer}"
    keys = f"pay:evt-1,timer:{timer},release:{task}"
    assert mask_value(keys) == keys
    # What is not a UUID is still masked, on either side of one.
    assert mask_value(f"5550123456 timer:{timer} x@y.org 12345678") == (
        f"[PHONE] timer:{timer} [EMAIL] [NUMBER]"
    )


def test_mask_identifiers_masks_string_metadata() -> None:
    tracer, exporter = make_tracer(mask_identifiers=True, user_hash_salt="salt")
    turn_id = "12345678-1234-5678-1234-567812345678"
    spec = turn_spec(metadata={"turn_id": turn_id, "contact": "asha@example.com", "seq": 3})
    with tracer.span(spec) as span:
        span.update(metadata={"note": "called 5550123456", "attempts": 2})
    root = attrs(finished(tracer, exporter)[0])
    assert root["langfuse.observation.metadata.turn_id"] == turn_id
    assert root["langfuse.observation.metadata.contact"] == "[EMAIL]"
    assert root["langfuse.observation.metadata.note"] == "called [PHONE]"
    assert str(root["langfuse.observation.metadata.seq"]) == "3"
    assert str(root["langfuse.observation.metadata.attempts"]) == "2"


def test_metadata_is_sent_as_is_when_masking_is_off() -> None:
    tracer, exporter = make_tracer()
    with tracer.span(turn_spec(metadata={"note": "called 5550123456"})):
        pass
    root = attrs(finished(tracer, exporter)[0])
    assert root["langfuse.observation.metadata.note"] == "called 5550123456"


def test_update_adds_trace_tags_on_a_root_span_only() -> None:
    tracer, exporter = make_tracer(tenant_id="acme")
    with tracer.span(turn_spec()) as turn:
        with tracer.span(SpanSpec(kind=SpanKind.TOOL, name="lookup")) as tool:
            tool.update(tags=("ignored",))
        turn.update(tags=("failed", "channel:cli"))
        turn.update(tags=("action:Help",))
    spans = finished(tracer, exporter)
    tags = attrs(by_name(spans, "turn"))["langfuse.trace.tags"]
    assert list(tags) == [  # type: ignore[call-overload]
        "channel:cli",
        "graph:g@1",
        "tenant:acme",
        "failed",
        "action:Help",
    ]
    assert "ignored" not in str(attrs(by_name(spans, "lookup")).get("langfuse.trace.tags", ""))


def test_usage_details_never_counts_a_token_twice() -> None:
    usage = Usage(input_tokens=100, output_tokens=20, cached_tokens=60, thinking_tokens=7)
    details = usage_details(usage)
    assert details == {
        "input": 40,
        "input_cached_tokens": 60,
        "output": 20,
        "output_reasoning_tokens": 7,
        "total": 127,
    }
    assert sum(v for k, v in details.items() if k != "total") == details["total"]


def test_usage_details_with_everything_cached_or_a_bad_cached_count() -> None:
    assert usage_details(Usage(input_tokens=10, output_tokens=1, cached_tokens=10)) == {
        "input_cached_tokens": 10,
        "output": 1,
        "total": 11,
    }
    # A cached count above the prompt count never makes `input` negative.
    assert usage_details(Usage(input_tokens=10, cached_tokens=15)) == {
        "input_cached_tokens": 10,
        "total": 10,
    }


def test_a_wake_records_the_trace_id_of_the_turn_it_follows() -> None:
    tracer, exporter = make_tracer(mask_identifiers=True)
    turn_id = "0193c0de-0000-7000-8000-123456789012"
    wake_spec = SpanSpec(
        kind=SpanKind.WAKE,
        name="wake:timer",
        trace_key="traversal:TIMER:4",
        origin_trace_key=turn_id,
        metadata={"origin_turn_id": turn_id},
    )
    with tracer.span(turn_spec(trace_key=turn_id)):
        pass
    with tracer.span(wake_spec):
        pass
    spans = finished(tracer, exporter)

    turn, wake = by_name(spans, "turn"), by_name(spans, "wake:timer")
    assert wake.context.trace_id != turn.context.trace_id, "they stay separate traces"
    linked = attrs(wake)["langfuse.observation.metadata.origin_trace_id"]
    assert linked == format(turn.context.trace_id, "032x"), "not masked, and the turn's own id"
    assert attrs(wake)["langfuse.observation.metadata.origin_turn_id"] == turn_id
    assert "langfuse.observation.metadata.origin_trace_id" not in attrs(turn)


def test_an_intake_span_is_a_root_with_its_own_trace_tags() -> None:
    tracer, exporter = make_tracer(tenant_id="acme")
    spec = SpanSpec(kind=SpanKind.INTAKE, name="webhook", tags=("intake:webhook",))
    with tracer.span(spec) as span:
        span.update(metadata={"result": "matched"}, tags=("webhook:matched",))
    (root,) = finished(tracer, exporter)

    assert root.parent is None
    assert set(attrs(root)["langfuse.trace.tags"]) == {  # type: ignore[call-overload]
        "intake:webhook",
        "webhook:matched",
        "tenant:acme",
    }
    assert attrs(root)["langfuse.observation.metadata.result"] == "matched"
