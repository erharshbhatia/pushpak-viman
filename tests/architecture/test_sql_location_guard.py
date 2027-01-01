"""SQL strings live only in engine/persistence/postgres (and migrations)."""

from pathlib import Path

from scripts.check_sql_location import find_sql
from tests.conftest import REPO_ROOT


def test_sql_outside_postgres_is_reported(tmp_path: Path) -> None:
    runtime = tmp_path / "engine" / "src" / "engine" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "leak.py").write_text('QUERY = "SELECT * FROM engine.traversal"\n')
    postgres = tmp_path / "engine" / "src" / "engine" / "persistence" / "postgres"
    postgres.mkdir(parents=True)
    (postgres / "ok.py").write_text('QUERY = "SELECT 1"\n')

    found = find_sql(tmp_path)

    assert len(found) == 1
    assert found[0].startswith("engine/src/engine/runtime/leak.py:1:")


def test_repository_is_clean() -> None:
    assert find_sql(REPO_ROOT) == []
