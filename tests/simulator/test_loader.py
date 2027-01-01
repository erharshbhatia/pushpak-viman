"""Loader: `tests.yaml` → `LoadedSuite`, or errors that name file, line, and YAML path."""

from pathlib import Path

from simulator.loader import LoadedSuite, SpecError, find_tests_file, load_tests_file

VALID = """\
scenarios:
  - id: P1
    title: pays
    contact: {channel: CLI, mobile: "5550100001"}
    script:
      - user: "I want to show my usage"
      - user: {button: yes}
      - expect: {cursor: confirm_pay}
    assert:
      outcome: PAID
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "tests.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _errors(result: LoadedSuite | list[SpecError]) -> list[SpecError]:
    assert isinstance(result, list), result
    return result


def test_valid_file_loads_with_entry_positions(tmp_path: Path) -> None:
    loaded = load_tests_file(_write(tmp_path, VALID))

    assert isinstance(loaded, LoadedSuite)
    assert loaded.suite.scenarios[0].id == "P1"
    location = loaded.entry_location(0, 2)
    assert location is not None
    assert location.line == 8
    assert_at = loaded.assert_location(0)
    assert assert_at is not None
    assert assert_at.line == 9


def test_yes_button_stays_a_string(tmp_path: Path) -> None:
    loaded = load_tests_file(_write(tmp_path, VALID))

    assert isinstance(loaded, LoadedSuite)
    assert loaded.suite.scenarios[0].script[1].model_dump() == {"user": {"button": "yes"}}


def test_bad_entry_error_names_the_line(tmp_path: Path) -> None:
    text = VALID.replace(
        "      - expect: {cursor: confirm_pay}", "      - expct: {cursor: confirm_pay}"
    )

    (error,) = _errors(load_tests_file(_write(tmp_path, text)))

    assert error.line == 8
    assert error.yaml_path == "scenarios[0].script[2]"
    assert "exactly one of" in error.message
    assert error.render().startswith(f"{tmp_path / 'tests.yaml'}:8:")


def test_nested_value_error_points_inside_the_entry(tmp_path: Path) -> None:
    text = VALID.replace("{cursor: confirm_pay}", "{cursor: confirm_pay, status: NAPPING}")

    (error,) = _errors(load_tests_file(_write(tmp_path, text)))

    assert error.yaml_path == "scenarios[0].script[2].expect.status"
    assert error.line == 8


def test_missing_required_key_is_named(tmp_path: Path) -> None:
    text = VALID.replace("    title: pays\n", "")

    (error,) = _errors(load_tests_file(_write(tmp_path, text)))

    assert error.yaml_path == "scenarios[0].title"
    assert error.message == "required key is missing"
    assert error.line == 2


def test_yaml_syntax_error_has_a_line(tmp_path: Path) -> None:
    (error,) = _errors(load_tests_file(_write(tmp_path, "scenarios:\n  - id: [P1\n")))

    assert error.line is not None


def test_missing_file_is_an_error_not_an_exception(tmp_path: Path) -> None:
    (error,) = _errors(load_tests_file(tmp_path / "tests.yaml"))

    assert error.message == "file not found"


def test_find_tests_file(tmp_path: Path) -> None:
    assert find_tests_file(tmp_path) is None

    path = _write(tmp_path, VALID)

    assert find_tests_file(tmp_path) == path
