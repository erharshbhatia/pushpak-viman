"""Tracing in operation: a bounded close that cannot hold the process, a shared SDK
client that outlives the tracers closed before the last one, the startup connection check,
and the environment and release on exported spans."""

import asyncio
import dataclasses
import itertools
import threading
import time

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from structlog.testing import capture_logs

from engine.bootstrap import build_container, build_tracer
from engine.observability import langfuse_tracer
from engine.observability.langfuse_tracer import (
    LangfuseConfig,
    LangfuseTracer,
    build_langfuse_client,
)
from engine.observability.tracing import NoOpTracer, SpanKind, SpanSpec
from engine.settings import TracingSettings
from tests.conftest import make_settings

_keys = itertools.count()


def config(**overrides: object) -> LangfuseConfig:
    fields: dict[str, object] = {
        "public_key": f"pk-ops-{next(_keys)}",
        "secret_key": "sk-test",
        "host": "http://127.0.0.1:9",
    }
    fields.update(overrides)
    return LangfuseConfig(**fields)  # type: ignore[arg-type]


class Rejected(Exception):
    status_code = 401


class FakeClient:
    """Stands in for the SDK client: counts calls, and can block or fail on demand."""

    def __init__(self, *, check: object = True, hold: threading.Event | None = None) -> None:
        self.calls: list[str] = []
        self.checked = threading.Event()
        self._check = check
        self._hold = hold

    def flush(self) -> None:
        self.calls.append("flush")
        if self._hold is not None:
            self._hold.wait()

    def shutdown(self) -> None:
        self.calls.append("shutdown")

    def auth_check(self) -> bool:
        self.calls.append("auth_check")
        try:
            if isinstance(self._check, Exception):
                raise self._check
            return bool(self._check)
        finally:
            self.checked.set()


def tracer_on(client: FakeClient, settings: LangfuseConfig | None = None) -> LangfuseTracer:
    return LangfuseTracer(client, settings or config())  # type: ignore[arg-type]


def check_events(client: FakeClient, tracer: LangfuseTracer) -> list[dict[str, object]]:
    with capture_logs() as logs:
        tracer.verify_in_background()
        assert client.checked.wait(5)
        for thread in threading.enumerate():
            if thread.name == "tracing-check":
                thread.join(5)
    return [
        {key: value for key, value in entry.items() if key != "logger"}
        for entry in logs
        if str(entry["event"]).startswith("tracing.check")
    ]


# --- close ---------------------------------------------------------------------------------


async def test_a_stuck_flush_is_given_up_on_and_cannot_hold_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(langfuse_tracer, "_FLUSH_TIMEOUT_S", 0.2)
    release = threading.Event()
    tracer = tracer_on(FakeClient(hold=release))
    executor_threads = {t for t in threading.enumerate() if t.name.startswith("asyncio_")}

    started = time.monotonic()
    with capture_logs() as logs:
        await tracer.aclose()

    assert time.monotonic() - started < 5
    assert [entry["event"] for entry in logs] == ["tracing.flush_failed"]
    stuck = [t for t in threading.enumerate() if t.name == "tracing-flush"]
    assert stuck
    assert all(thread.daemon for thread in stuck)
    assert {t for t in threading.enumerate() if t.name.startswith("asyncio_")} == executor_threads
    release.set()
    for thread in stuck:
        thread.join(5)


def test_a_flush_that_ends_after_the_loop_closed_is_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(langfuse_tracer, "_FLUSH_TIMEOUT_S", 0.05)
    release = threading.Event()
    tracer = tracer_on(FakeClient(hold=release))
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(tracer.aclose())
    finally:
        loop.close()

    release.set()
    for thread in threading.enumerate():
        if thread.name == "tracing-flush":
            thread.join(5)
            assert not thread.is_alive()


async def test_close_flushes_and_shuts_the_client_down_once() -> None:
    client = FakeClient()
    tracer = tracer_on(client)

    await tracer.aclose()
    await tracer.aclose()

    assert client.calls == ["flush", "shutdown"]


async def test_tracers_sharing_a_key_leave_the_client_up_until_the_last_one_closes() -> None:
    # The SDK hands every tracer built with one public key the same client.
    client, shared = FakeClient(), config()
    long_lived, short_lived = tracer_on(client, shared), tracer_on(client, shared)

    await short_lived.aclose()
    assert client.calls == ["flush"]

    await long_lived.aclose()
    assert client.calls == ["flush", "flush", "shutdown"]


# --- startup connection check --------------------------------------------------------------


def test_rejected_keys_log_one_warning_without_the_keys() -> None:
    client = FakeClient(check=Rejected("Invalid credentials for sk-test"))
    settings = config()
    tracer = tracer_on(client, settings)

    events = check_events(client, tracer)

    assert events == [
        {
            "event": "tracing.check_failed",
            "log_level": "warning",
            "reason": "keys rejected",
            "host": settings.host,
            "status": 401,
            "error": "Rejected",
        }
    ]
    assert settings.secret_key not in str(events)
    assert settings.public_key not in str(events)


def test_an_unreachable_host_logs_one_warning() -> None:
    client = FakeClient(check=ConnectionError("refused"))

    events = check_events(client, tracer_on(client))

    assert [(e["event"], e["reason"], e["error"]) for e in events] == [
        ("tracing.check_failed", "host unreachable or check failed", "ConnectionError")
    ]


def test_working_keys_log_that_the_check_passed() -> None:
    client = FakeClient(check=True)

    events = check_events(client, tracer_on(client))

    assert [(e["event"], e["log_level"]) for e in events] == [("tracing.check_passed", "info")]


def test_the_check_runs_once_per_process_for_a_host_and_key() -> None:
    client, shared = FakeClient(), config()
    first, second = tracer_on(client, shared), tracer_on(client, shared)

    check_events(client, first)
    second.verify_in_background()
    first.verify_in_background()

    assert client.calls.count("auth_check") == 1


def test_the_check_does_not_wait_for_the_answer() -> None:
    release = threading.Event()

    class Slow(FakeClient):
        def auth_check(self) -> bool:
            release.wait()
            return super().auth_check()

    client = Slow()
    started = time.monotonic()
    tracer_on(client).verify_in_background()
    assert time.monotonic() - started < 1
    assert not client.checked.is_set()
    release.set()
    assert client.checked.wait(5)


def test_a_check_that_cannot_start_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_threads(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading, "Thread", no_threads)
    with capture_logs() as logs:
        tracer_on(FakeClient()).verify_in_background()
    assert [entry["event"] for entry in logs] == ["tracing.check_not_started"]


# --- wiring --------------------------------------------------------------------------------


def active_settings(**overrides: object) -> TracingSettings:
    fields: dict[str, object] = {
        "enabled": True,
        "public_key": f"pk-ops-{next(_keys)}",
        "secret_key": "sk-secret-value",
        "host": "http://127.0.0.1:9",
        "mask_identifiers": False,
    }
    fields.update(overrides)
    return TracingSettings(**fields)  # type: ignore[arg-type]


def test_build_tracer_logs_what_is_active_and_never_the_keys() -> None:
    settings = active_settings(environment="stage", release="1.2.3")
    with capture_logs() as logs:
        tracer = build_tracer(settings)

    assert isinstance(tracer, LangfuseTracer)
    assert [{k: v for k, v in entry.items() if k != "logger"} for entry in logs] == [
        {
            "event": "tracing.enabled",
            "log_level": "info",
            "host": "http://127.0.0.1:9",
            "environment": "stage",
            "release": "1.2.3",
            "sample_rate": 1.0,
            "capture_content": True,
            "mask_identifiers": False,
        }
    ]


def test_build_tracer_checks_the_connection_only_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[LangfuseTracer] = []
    monkeypatch.setattr(LangfuseTracer, "verify_in_background", lambda self: checked.append(self))

    plain = build_tracer(active_settings())
    assert checked == []

    verified = build_tracer(active_settings(), verify=True)
    assert checked == [verified]
    assert plain is not verified


def test_tracing_off_builds_no_client_and_starts_no_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("tracing is off: nothing of the adapter may run")

    # The developer's environment may switch tracing on; this test is about it being off.
    monkeypatch.setenv("RE_TRACING__ENABLED", "false")
    monkeypatch.setattr(langfuse_tracer, "build_langfuse_client", unexpected)
    monkeypatch.setattr(LangfuseTracer, "verify_in_background", unexpected)
    with capture_logs() as logs:
        container = build_container(make_settings(), persistence="memory", configure_logs=False)

    assert isinstance(container.tracer, NoOpTracer)
    assert [entry for entry in logs if str(entry["event"]).startswith("tracing.")] == []


async def test_the_container_still_flushes_spans_when_an_earlier_close_step_fails() -> None:
    closed: list[str] = []

    class BrokenModels:
        async def aclose(self) -> None:
            closed.append("models")
            raise RuntimeError("model client down")

    class Spans:
        async def aclose(self) -> None:
            closed.append("tracer")

    built = build_container(make_settings(), persistence="memory", configure_logs=False)
    container = dataclasses.replace(
        built,
        models=BrokenModels(),  # type: ignore[arg-type]
        tracer=Spans(),  # type: ignore[arg-type]
    )

    with capture_logs() as logs, pytest.raises(RuntimeError, match="model client down"):
        await container.aclose()

    assert closed == ["models", "tracer"]
    assert [(e["event"], e["step"]) for e in logs] == [("container.close_failed", "models")]
    await built.models.aclose()


# --- environment and release ---------------------------------------------------------------


def test_environment_and_release_reach_every_exported_span() -> None:
    settings = config(environment="stage", release="2026.12.16-abc123")
    exporter = InMemorySpanExporter()
    tracer = LangfuseTracer(build_langfuse_client(settings, span_exporter=exporter), settings)

    visit = SpanSpec(kind=SpanKind.VISIT, name="Ask")
    with tracer.span(SpanSpec(kind=SpanKind.TURN, name="turn", trace_key="t")), tracer.span(visit):
        pass
    tracer._client.flush()

    spans = exporter.get_finished_spans()
    assert {span.name for span in spans} == {"turn", "Ask"}
    for span in spans:
        attributes = dict(span.attributes or {})
        assert attributes["langfuse.environment"] == "stage"
        assert attributes["langfuse.release"] == "2026.12.16-abc123"


def test_masking_without_a_salt_warns_at_startup_and_still_traces() -> None:
    with capture_logs() as logs:
        tracer = build_tracer(active_settings(mask_identifiers=True))
    assert isinstance(tracer, LangfuseTracer)
    warning = next(entry for entry in logs if entry["event"] == "tracing.user_hash_unsalted")
    assert warning["log_level"] == "warning"
    assert "RE_TRACING__USER_HASH_SALT" in str(warning["reason"])


def test_masking_with_a_salt_or_no_masking_does_not_warn() -> None:
    salted = active_settings(mask_identifiers=True, user_hash_salt="s3cret")
    with capture_logs() as logs:
        build_tracer(salted)
        build_tracer(active_settings())
    assert "tracing.user_hash_unsalted" not in [entry["event"] for entry in logs]
