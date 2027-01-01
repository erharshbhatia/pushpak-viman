"""The teams file: titles and optional reasons per queue, in file order; missing file = none."""

from pathlib import Path

import pytest

from engine.application.builder.teams import TeamConfigError, TeamInfo, load_teams


def test_teams_read_in_file_order(tmp_path: Path) -> None:
    path = tmp_path / "teams.yaml"
    path.write_text("b_team:\n  title: Team B\na_team:\n  title: Team A\n  reasons: [Slow]\n")

    assert load_teams(path) == (
        TeamInfo(name="b_team", title="Team B"),
        TeamInfo(name="a_team", title="Team A", reasons=("Slow",)),
    )


def test_missing_file_means_no_teams(tmp_path: Path) -> None:
    assert load_teams(tmp_path / "none.yaml") == ()


def test_a_team_without_a_title_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "teams.yaml"
    path.write_text("x:\n  reasons: [Slow]\n")

    with pytest.raises(TeamConfigError):
        load_teams(path)
