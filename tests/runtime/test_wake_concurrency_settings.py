"""`RE_RUNTIME__WAKE_CONCURRENCY`: default, environment, bounds, and the worker's
startup warning when the wakes could outgrow the connection pool."""

import pytest
from pydantic import ValidationError
from structlog.testing import capture_logs

from engine.bootstrap import CONNECTIONS_PER_WAKE, WAKE_POOL_HEADROOM, warn_if_wakes_exceed_pool
from engine.settings import DatabaseSettings, RuntimeSettings, Settings


def _settings(*, wakes: int, pool_size: int = 5, max_overflow: int = 5) -> Settings:
    return Settings(
        _env_file=None,
        db=DatabaseSettings(pool_size=pool_size, max_overflow=max_overflow),
        runtime=RuntimeSettings(wake_concurrency=wakes),
    )


def test_the_default_fits_the_default_pool_with_headroom() -> None:
    settings = Settings(_env_file=None)
    needed = CONNECTIONS_PER_WAKE * settings.runtime.wake_concurrency + WAKE_POOL_HEADROOM
    assert settings.runtime.wake_concurrency == 4
    assert needed == settings.db.pool_size + settings.db.max_overflow


def test_wake_concurrency_is_read_from_the_prefixed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RE_RUNTIME__WAKE_CONCURRENCY", "3")
    assert Settings(_env_file=None).runtime.wake_concurrency == 3


def test_wake_concurrency_is_at_least_one() -> None:
    with pytest.raises(ValidationError):
        RuntimeSettings(wake_concurrency=0)


def test_the_worker_warns_when_wakes_could_exhaust_the_pool() -> None:
    with capture_logs() as logs:
        assert warn_if_wakes_exceed_pool(_settings(wakes=5)) is True
    (event,) = [e for e in logs if e["event"] == "worker.wake_concurrency_exceeds_pool"]
    assert (event["wake_concurrency"], event["pool_size"], event["max_overflow"]) == (5, 5, 5)
    assert event["connections_needed"] == 12
    assert event["log_level"] == "warning"


def test_the_worker_stays_quiet_when_the_pool_has_room() -> None:
    with capture_logs() as logs:
        assert warn_if_wakes_exceed_pool(_settings(wakes=4)) is False
        assert warn_if_wakes_exceed_pool(_settings(wakes=8, pool_size=10, max_overflow=8)) is False
    assert logs == []
