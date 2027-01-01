"""structlog to the terminal with trace IDs bound from context.

Log events, not prose: `log.info("visit.completed", edge_label=..., to_node_id=...)`.
Never log secrets, tokens, or PII.
"""

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TextIO, cast

import structlog
from structlog.typing import EventDict, FilteringBoundLogger, Processor, WrappedLogger

from engine.observability.trace_ids import current_trace_ids
from engine.settings import LoggingSettings


def configure_logging(settings: LoggingSettings, *, stream: TextIO | None = None) -> None:
    """Configure structlog and route stdlib logs (sqlalchemy, alembic) through the same renderer.

    Called once from the composition root. `stream` defaults to stderr; tests pass a buffer.
    Handlers installed by others (e.g. pytest's caplog) are left in place.
    """
    level = logging.getLevelNamesMapping()[settings.level]
    output = stream if stream is not None else sys.stderr
    renderer: Processor = (
        structlog.processors.JSONRenderer(default=str)
        if settings.format == "json"
        else structlog.dev.ConsoleRenderer(colors=output.isatty())
    )
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        bind_trace_ids,
        structlog.processors.add_log_level,
        # Log timestamps are observability metadata, not domain time; the wall clock is fine.
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    structlog.configure(
        processors=[
            *shared,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=output),
        cache_logger_on_first_use=False,
    )
    _route_stdlib(output, renderer, shared, level=max(level, logging.WARNING))
    # addFilter keeps one copy of an equal filter, so configuring again adds nothing.
    logging.getLogger("uvicorn.access").addFilter(without_query)


def without_query(record: logging.LogRecord) -> bool:
    """Leave the query string out of uvicorn's request log: chat requests name the customer
    and carry search words there. uvicorn's arguments: client, method, path, version, status."""
    if isinstance(record.args, tuple) and len(record.args) == 5:
        client, method, path, version, status = record.args
        record.args = (client, method, str(path).partition("?")[0], version, status)
    return True


def reset_logging() -> None:
    """Undo `configure_logging`: structlog defaults, and our root handler removed.

    Loggers resolve the configuration on every call, so a configuration that points at a
    stream someone has since closed (a test's captured stderr) would break every later event.
    """
    structlog.reset_defaults()
    root = logging.getLogger()
    for existing in [h for h in root.handlers if isinstance(h, _EngineHandler)]:
        root.removeHandler(existing)


class _EngineHandler(logging.StreamHandler[TextIO]):
    """Marker type so reconfiguring replaces only our own root handler."""


def _route_stdlib(
    output: TextIO, renderer: Processor, shared: list[Processor], *, level: int
) -> None:
    handler = _EngineHandler(output)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
        )
    )
    root = logging.getLogger()
    for existing in [h for h in root.handlers if isinstance(h, _EngineHandler)]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)


def get_logger(name: str | None = None) -> FilteringBoundLogger:
    """A logger for `name` (usually `__name__`); trace IDs are added to every event.

    Modules call this at import, before the composition root runs `configure_logging`. The
    logger is therefore lazy: every call assembles it from the configuration current at that
    moment (level, format, stream), so `RE_LOGGING__*` applies to module loggers too. Binding
    eagerly here would build it from structlog's defaults and freeze them.
    """
    if not name:
        return cast(FilteringBoundLogger, structlog.get_logger())
    return cast(FilteringBoundLogger, _NamedLazyLogger(name))


class _NamedLazyLogger:
    """A proxy that binds `logger=<name>` onto a freshly configured logger per call.

    structlog's own lazy proxy cannot carry this context: `get_logger(logger=...)` collides
    with `wrap_logger`'s `logger` parameter.
    """

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, attribute: str) -> object:
        return getattr(structlog.get_logger().bind(logger=self._name), attribute)

    def __repr__(self) -> str:
        return f"<lazy logger {self._name!r}>"


@contextmanager
def log_context(**fields: str) -> Iterator[None]:
    """Add `fields` to every log event emitted inside the block, in this task and the code it
    awaits (structlog context variables; e.g. a preview world's engine logs carry
    `preview_id`). Never pass PII."""
    with structlog.contextvars.bound_contextvars(**fields):
        yield


def bind_trace_ids(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """structlog processor: add the IDs in scope; explicit event fields win."""
    for key, value in current_trace_ids().as_log_fields().items():
        event_dict.setdefault(key, value)
    return event_dict
