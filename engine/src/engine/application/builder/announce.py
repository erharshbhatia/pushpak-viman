"""Telling every process that stored graphs changed, after the commit."""

from engine.observability.logging import get_logger
from engine.persistence.ports.graph_notifier import GraphChangeNotifier

log = get_logger(__name__)


async def announce_change(notifier: GraphChangeNotifier) -> None:
    """Send the change notification. Call only after the commit.

    The notification is a hint: every process also reloads every `RE_BUILDER__RELOAD_POLL_S`.
    A failure to send it is logged (`graph.notify.failed`) and never turns the committed
    change into a reported failure."""
    try:
        await notifier.notify()
    except Exception as error:
        # The change is committed; the poll delivers it within one interval.
        log.warning("graph.notify.failed", error=type(error).__name__, detail=str(error))
