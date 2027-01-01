"""A `model` test without GOOGLE_API_KEY fails with a message naming `.env`."""

import pytest

from tests.conftest import REPO_ROOT


def test_model_test_fails_without_key(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("RE_MODELS__GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    pytester.makeini("[pytest]\nmarkers =\n    model: real Gemini\n")
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.model
        def test_reaches_gemini():
            pass
        """
    )

    result = pytester.runpytest_subprocess("-p", "tests.model_guard", "-m", "model")

    result.assert_outcomes(errors=1)  # setup failure: reported as an error, exit code != 0
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*GOOGLE_API_KEY is not set*.env*"])


def test_model_test_runs_when_key_is_present(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-not-used")
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    pytester.makeini("[pytest]\nmarkers =\n    model: real Gemini\n")
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.model
        def test_reaches_gemini():
            pass
        """
    )

    result = pytester.runpytest_subprocess("-p", "tests.model_guard", "-m", "model")

    result.assert_outcomes(passed=1)
