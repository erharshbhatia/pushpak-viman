"""Where the harness's Postgres comes from: a throwaway testcontainer (the default for
`rengine sim run`), or a URL the caller owns. Either way the schema is migrated to head once
and emptied before every scenario, so never point it at a database whose data matters.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

POSTGRES_IMAGE = "postgres:16-alpine"


class NoDatabase(RuntimeError):
    """No URL was given and no testcontainer could be started."""


@contextmanager
def throwaway_postgres(image: str = POSTGRES_IMAGE) -> Iterator[str]:
    """Start a Postgres testcontainer (Docker) and yield its URL; stopped on exit.

    `testcontainers` is a workspace dev tool, imported only here and only when used."""
    try:
        from testcontainers.community.postgres import PostgresContainer
    except ImportError as error:  # a runtime without the dev tools
        raise NoDatabase(
            "testcontainers is not installed; pass --database-url or run `uv sync`"
        ) from error
    container: Any = PostgresContainer(image, driver="psycopg")
    try:
        container.start()
    except Exception as error:  # Docker down or unreachable: report, don't trace
        raise NoDatabase(
            f"could not start a Postgres container ({error}); is Docker up?"
        ) from error
    try:
        yield str(container.get_connection_url())
    finally:
        container.stop()
