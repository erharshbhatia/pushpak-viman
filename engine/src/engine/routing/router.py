"""Root-graph selection for an intent: catalog lookup, channel eligibility.

v0 retrieves the whole (small) catalog; there are no variants or eligibility expressions in
the current graphs, so eligibility is the graph's supported channels.
"""

from collections.abc import Sequence

from engine.domain.contact import ContactChannel
from engine.routing.catalog import CatalogSource, IntentCatalog, IntentEntry


class WholeCatalogRetriever:
    """`IntentRetriever` for small catalogs: every eligible intent, in catalog order."""

    def __init__(self, catalog: CatalogSource) -> None:
        self._catalog = catalog

    def candidates(
        self, text: str, *, channel: ContactChannel | None, limit: int
    ) -> Sequence[IntentEntry]:
        return [e for e in self._catalog.current().entries() if is_eligible(e, channel)][:limit]


class Router:
    """Reads its catalog from a `CatalogSource` on every call, so a reload of the registry
    (a new active version) reaches routing without rebuilding the conversation layer."""

    def __init__(self, catalog: CatalogSource) -> None:
        self._source = catalog

    @property
    def catalog(self) -> IntentCatalog:
        return self._source.current()

    def select(self, intent: str, *, channel: ContactChannel | None) -> IntentEntry | None:
        """The root graph serving `intent` on `channel`, or None (unknown or ineligible)."""
        entry = self.catalog.get(intent)
        return entry if entry is not None and is_eligible(entry, channel) else None

    def menu(
        self, *, channel: ContactChannel | None, exclude: frozenset[str] = frozenset()
    ) -> list[IntentEntry]:
        """Intents offered in the menu: the eligible ones that declare a menu button, or every
        eligible one when none declares a button."""
        eligible = [
            e for e in self.catalog.entries() if is_eligible(e, channel) and e.intent not in exclude
        ]
        with_buttons = [e for e in eligible if e.buttons]
        return with_buttons or eligible


def is_eligible(entry: IntentEntry, channel: ContactChannel | None) -> bool:
    """`entry` serves contacts on `channel`: it names no channels, or names this contact
    channel (any case, as `requires.channels` allows). The adapter's name plays no part, so a
    channel adapter may be called anything (`webchat` serves `WEB` contacts)."""
    if not entry.channels:
        return True
    return channel is not None and channel.value in {c.upper() for c in entry.channels}
