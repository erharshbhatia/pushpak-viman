"""Keyword search over the bundled help articles: enough for a demo, and the same every run."""

import re

from connectors_gpucloud.models import KnowledgeArticle

_WORD = re.compile(r"[a-z0-9]+")
_COMMON = frozenset(
    {"a", "an", "and", "are", "for", "from", "gpu", "how", "i", "in", "instance", "is", "it"}
    | {"me", "my", "of", "on", "or", "the", "to", "what", "when", "why", "with"}
)
TITLE_WEIGHT = 3


def search(articles: list[KnowledgeArticle], query: str, *, limit: int) -> list[KnowledgeArticle]:
    """The articles sharing the most words with `query`, best first; none when none do."""
    wanted = _words(query)
    scored = [
        (TITLE_WEIGHT * len(wanted & _words(item.title)) + len(wanted & _words(item.body)), item)
        for item in articles
    ]
    found = [(score, item) for score, item in scored if score > 0]
    found.sort(key=lambda pair: (-pair[0], pair[1].article_id))
    return [item for _, item in found[:limit]]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _COMMON
