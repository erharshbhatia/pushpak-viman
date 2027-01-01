"""`ConnectionSource`: how a Postgres repository reaches its unit of work's connection."""

from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncConnection

type ConnectionSource = Callable[[], AsyncConnection]
"""Returns the unit of work's connection; raises `UnitOfWorkMisuse` once it has closed."""
