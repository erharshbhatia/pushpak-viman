from pathlib import Path

import pytest

from engine.settings import Settings


def test_defaults_point_at_local_compose_postgres() -> None:
    settings = Settings(_env_file=None)

    assert settings.db.url.endswith("@localhost:55433/engine")
    assert settings.logging.format == "console"


def test_nested_values_come_from_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RE_DB__URL", "postgresql+psycopg://u:p@db:5432/x")
    monkeypatch.setenv("RE_LOGGING__FORMAT", "json")
    monkeypatch.setenv("DB__URL", "postgresql+psycopg://ignored/without-prefix")

    settings = Settings(_env_file=None)

    assert settings.db.url == "postgresql+psycopg://u:p@db:5432/x"
    assert settings.logging.format == "json"


def test_google_api_key_is_read_unprefixed_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "from-env")

    key = Settings(_env_file=None).models.google_api_key

    assert key is not None
    assert key.get_secret_value() == "from-env"
    assert "from-env" not in repr(Settings(_env_file=None))


def test_dotenv_file_supplies_google_api_key_and_prefixed_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("GOOGLE_API_KEY=from-dotenv\nRE_LOGGING__LEVEL=WARNING\n")

    settings = Settings(_env_file=env_file)

    assert settings.models.google_api_key is not None
    assert settings.models.google_api_key.get_secret_value() == "from-dotenv"
    assert settings.logging.level == "WARNING"


def test_environment_wins_over_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "from-env")
    env_file = tmp_path / ".env"
    env_file.write_text("GOOGLE_API_KEY=from-dotenv\n")

    key = Settings(_env_file=env_file).models.google_api_key

    assert key is not None
    assert key.get_secret_value() == "from-env"


def test_missing_key_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    assert Settings(_env_file=None).models.google_api_key is None


def test_database_url_is_kept_out_of_repr() -> None:
    assert "engine:engine@" not in repr(Settings(_env_file=None))


def test_builder_settings_default_off_and_read_from_prefixed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stored graphs reload every 30 s by default; the builder API is off."""
    defaults = Settings(_env_file=None).builder
    assert (defaults.enabled, defaults.reload_poll_s, defaults.scenario_checker) == (
        False,
        30.0,
        None,
    )
    assert (defaults.check_lease_s, defaults.check_poll_s) == (900.0, 5.0)
    monkeypatch.setenv("RE_BUILDER__RELOAD_POLL_S", "2.5")
    monkeypatch.setenv("RE_BUILDER__SCENARIO_CHECKER", "simulator.checker:build")

    configured = Settings(_env_file=None).builder

    assert configured.reload_poll_s == 2.5
    assert configured.scenario_checker == "simulator.checker:build"


def test_the_speaking_step_is_off_by_default_and_bengali_is_its_default_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    speaking = Settings(_env_file=None).conversation.speaking
    assert speaking.enabled is False
    assert speaking.default_language == "bn"
    # 8 s in all for a chat reply, 4 s per call; one 3 s attempt on a phone call.
    assert speaking.timeout_s == 8.0
    assert speaking.attempt_timeout_s == 4.0
    assert speaking.spoken_timeout_s == 3.0
    assert speaking.profile_file == "config/conversation/speaking.yaml"

    monkeypatch.setenv("RE_CONVERSATION__SPEAKING__ENABLED", "true")
    monkeypatch.setenv("RE_CONVERSATION__SPEAKING__DEFAULT_LANGUAGE", "hi")
    switched = Settings(_env_file=None).conversation.speaking
    assert (switched.enabled, switched.default_language) == (True, "hi")

    monkeypatch.setenv("RE_CONVERSATION__SPEAKING__TIMEOUT_S", "10")
    monkeypatch.setenv("RE_CONVERSATION__SPEAKING__ATTEMPT_TIMEOUT_S", "5")
    monkeypatch.setenv("RE_CONVERSATION__SPEAKING__SPOKEN_TIMEOUT_S", "2.5")
    timed = Settings(_env_file=None).conversation.speaking
    assert (timed.timeout_s, timed.attempt_timeout_s, timed.spoken_timeout_s) == (10.0, 5.0, 2.5)
