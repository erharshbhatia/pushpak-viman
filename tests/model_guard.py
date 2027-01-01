"""pytest plugin: tests marked `model` fail (never skip) without GOOGLE_API_KEY."""

import pytest

from engine.settings import Settings

MISSING_KEY_MESSAGE = (
    "GOOGLE_API_KEY is not set. Model tests call the real Gemini API: add "
    "GOOGLE_API_KEY=<your key> to .env at the repository root, then rerun `make test-model`."
)


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("model") is None:
        return
    if Settings().models.google_api_key is None:
        pytest.fail(MISSING_KEY_MESSAGE, pytrace=False)
