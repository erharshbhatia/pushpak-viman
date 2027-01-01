"""Alembic environment: schema `engine`, compared against `postgres/tables.py`.

Migrations run on a synchronous psycopg 3 connection (same URL as the async engine), so they
work from a shell and from inside a running event loop (tests) alike.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.sql.schema import SchemaItem

from engine.persistence.postgres.tables import SCHEMA, metadata
from engine.settings import Settings

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _database_url() -> str:
    # Tests pass the URL of their Postgres container; everyone else uses Settings.
    url = config.attributes.get("database_url")
    return url if isinstance(url, str) else Settings().db.url


def _include_name(name: str | None, type_: str, parent_names: object) -> bool:
    # Only schema `engine` belongs to us; ignore anything else in the database.
    if type_ == "schema":
        return name == SCHEMA
    return True


def _include_object(
    obj: SchemaItem, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    return not (type_ == "table" and name == "alembic_version")


def _run(connection: Connection) -> None:
    # The version table lives in schema `engine`, so the schema must exist before Alembic
    # records the first revision; 0001_baseline creates it too (idempotently) as the record.
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    context.configure(
        connection=connection,
        target_metadata=metadata,
        version_table_schema=SCHEMA,
        include_schemas=True,
        include_name=_include_name,
        include_object=_include_object,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_online() -> None:
    # A role named like the schema (the dev role `engine`) has `engine` first on its default
    # search_path ("$user"), so Alembic would treat it as the unnamed default schema and skip
    # it when comparing (`alembic check`). Pin the default to `public` so `engine` is explicit.
    engine = create_engine(_database_url(), connect_args={"options": "-c search_path=public"})
    try:
        with engine.connect() as connection:
            _run(connection)
            connection.commit()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline (--sql) migrations are not supported; run against a database")
_run_online()
