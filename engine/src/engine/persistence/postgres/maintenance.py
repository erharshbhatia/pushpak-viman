"""Schema maintenance for throwaway databases: migrate to head, empty every engine table.

Used by the simulator harness and dev tooling through `engine.bootstrap`
(`migrate_database`, `reset_database`); the only callers that may wipe data. Production
databases are migrated with `alembic upgrade head` from the shell, never through here.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine

from engine.persistence.postgres.tables import metadata

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def upgrade_to_head(database_url: str) -> None:
    """Apply every Alembic migration to the database at `database_url` (synchronous)."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


async def truncate_engine_tables(engine: AsyncEngine) -> None:
    """Delete every row of every engine table (tables.py), in one statement."""
    names = ", ".join(f"{table.schema}.{table.name}" for table in metadata.sorted_tables)
    if not names:
        return
    async with engine.begin() as connection:
        await connection.exec_driver_sql(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
