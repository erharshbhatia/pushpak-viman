"""`IntentRetriever`: the candidate intents for an utterance."""

from collections.abc import Sequence
from typing import Protocol

from engine.routing.catalog import IntentEntry


class IntentRetriever(Protocol):
    def candidates(self, text: str, *, channel: str, limit: int) -> Sequence[IntentEntry]:
        """Up to `limit` intents the utterance may be about, best first."""
        ...
