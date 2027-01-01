"""The intent catalog, built from the active root graphs in the graph registry.

Each root graph declares its intents (id, description, examples, menu buttons, menu label);
the catalog indexes them with the graph that serves them. Routing offers only the active
version of each root graph. v0 has a handful of root intents, so the whole
catalog goes into the reading's input (`ReadingInput`); an embedding index
would sit behind `IntentRetriever` when there are hundreds.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from engine.graph.compiled import CompiledGraph
from engine.graph.registry import GraphRegistry
from engine.graph.vocabulary import Vocabulary, vocabulary_mismatch
from engine.observability.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class IntentEntry:
    intent: str
    description: str
    graph: str
    """Root graph `id@version` that serves the intent."""
    graph_id: str
    title: str
    examples: tuple[str, ...] = ()
    buttons: tuple[str, ...] = ()
    channels: frozenset[str] = frozenset()
    """Channels the graph supports (`requires.channels`); empty = every channel."""
    menu_label: str | None = None
    """The intent's `menu_label` in the catalog's language, else in `en`."""
    accepts: tuple[str, ...] = ()
    """Start-input names the intent's graph accepts; the reading may only use
    these as request detail keys. Empty when the graph accepts none, or when a
    name no longer matches the vocabulary (its starts then take no inputs)."""
    accept_descriptions: tuple[str, ...] = ()
    """The vocabulary's description of each name in `accepts`, in the same order."""
    about: str | None = None
    """The intent's authored customer phrase for the request (`intents[].about`): used in the
    conversation's plain fallback lines about it; never read by a model."""

    @property
    def label(self) -> str | None:
        """What a choice that starts this intent shows: its menu label; for an intent its
        author put on the menu (it declares a menu button) with no menu label, the title the
        menu shows; else None, and the intent is never offered as a choice (a graph
        title never reaches the customer as a button; V035 warns about the missing label)."""
        return self.menu_label or (self.title if self.buttons else None)


class IntentCatalog:
    def __init__(self, entries: Iterable[IntentEntry]) -> None:
        self._entries: dict[str, IntentEntry] = {}
        for entry in entries:
            if entry.intent in self._entries:
                raise ValueError(
                    f"intent {entry.intent} is declared by {self._entries[entry.intent].graph} "
                    f"and {entry.graph}"
                )
            self._entries[entry.intent] = entry

    @classmethod
    def from_graphs(
        cls,
        roots: Iterable[CompiledGraph],
        *,
        language: str = "en",
        vocabulary: Vocabulary | None = None,
    ) -> "IntentCatalog":
        """One entry per intent of each root graph given: pass one version per graph id (the
        active ones, `GraphRegistry.active_roots()`). Raises `ValueError` if two graphs declare
        the same intent."""
        return cls(
            entry
            for graph in roots
            for entry in intent_entries(graph, language=language, vocabulary=vocabulary)
        )

    def current(self) -> "IntentCatalog":
        """A fixed catalog is its own `CatalogSource`."""
        return self

    def get(self, intent: str) -> IntentEntry | None:
        return self._entries.get(intent)

    def entries(self) -> Sequence[IntentEntry]:
        return tuple(self._entries.values())

    def for_graph(self, graph_id: str) -> Sequence[IntentEntry]:
        return tuple(e for e in self._entries.values() if e.graph_id == graph_id)


def intent_entries(
    graph: CompiledGraph, *, language: str = "en", vocabulary: Vocabulary | None = None
) -> list[IntentEntry]:
    """The catalog entries of one root graph version, one per declared intent, with the
    start inputs the graph accepts (none without a vocabulary)."""
    accepts = _accepts(graph, vocabulary)
    return [
        IntentEntry(
            intent=intent.id,
            description=intent.description,
            graph=str(graph.ref),
            graph_id=graph.id,
            title=graph.spec.graph.title,
            examples=_examples(intent.examples, language),
            buttons=tuple(intent.buttons),
            channels=frozenset(
                graph.spec.requires.channels if graph.spec.requires is not None else ()
            ),
            menu_label=localized_label(intent.menu_label, language),
            accepts=tuple(name for name, _ in accepts),
            accept_descriptions=tuple(description for _, description in accepts),
            about=" ".join((intent.about or "").split()) or None,
        )
        for intent in graph.spec.intents or ()
    ]


def _accepts(graph: CompiledGraph, vocabulary: Vocabulary | None) -> list[tuple[str, str]]:
    """Each accepted name with its vocabulary description; none when a name does not match
    the vocabulary (the same rule the start-input fill applies)."""
    spec = graph.spec
    if vocabulary is None or not spec.accepts or vocabulary_mismatch(spec, vocabulary):
        return []
    found: list[tuple[str, str]] = []
    for name in spec.accepts:
        entry = vocabulary.get(name)
        found.append((name, entry.description if entry is not None else ""))
    return found


LABEL_FALLBACK_LANGUAGE = "en"


def _examples(examples: Mapping[str, Sequence[str]], language: str) -> tuple[str, ...]:
    """The examples in `language`, then the `en` ones (deduplicated): a catalog in another
    language still shows the examples the author wrote in `en`."""
    languages = dict.fromkeys((language, LABEL_FALLBACK_LANGUAGE))
    return tuple(dict.fromkeys(e for lang in languages for e in examples.get(lang, ())))


def localized_label(labels: Mapping[str, str], language: str) -> str | None:
    """The label for `language`, else the `en` one; a blank label counts as absent (the same
    language fallback as responses, graph-format §8)."""
    for lang in dict.fromkeys((language, LABEL_FALLBACK_LANGUAGE)):
        text = " ".join(labels.get(lang, "").split())
        if text:
            return text
    return None


class CatalogSource(Protocol):
    def current(self) -> IntentCatalog:
        """The catalog to route this turn with."""
        ...


class ActiveCatalog:
    """`CatalogSource` over the registry's active root graphs, rebuilt whenever the registry
    changes (a reload after activate, retire or publish), so routing follows the active
    pointer without a restart.

    Activation refuses an intent another active root serves, so a clash can only come
    from data written around that rule. It costs only the graphs involved: graphs the previous
    catalog offered keep their intents, then graphs by id; a graph declaring an intent already
    taken is left out whole (`routing.catalog.intent_clash`), and every other graph is still
    offered."""

    def __init__(
        self,
        graphs: GraphRegistry,
        *,
        language: str = "en",
        vocabulary: Vocabulary | None = None,
    ) -> None:
        self._graphs = graphs
        self._language = language
        self._vocabulary = vocabulary
        self._generation = -1
        self._catalog = IntentCatalog(())

    def current(self) -> IntentCatalog:
        generation = self._graphs.generation
        if generation != self._generation:
            self._catalog = self._rebuild(self._graphs.active_roots())
            self._generation = generation
        return self._catalog

    def _rebuild(self, roots: Sequence[CompiledGraph]) -> IntentCatalog:
        offered = {entry.graph_id for entry in self._catalog.entries()}
        ordered = sorted(roots, key=lambda graph: (graph.id not in offered, graph.id))
        taken: dict[str, str] = {}
        entries: list[IntentEntry] = []
        for graph in ordered:
            mine = intent_entries(graph, language=self._language, vocabulary=self._vocabulary)
            ids = [entry.intent for entry in mine]
            clashing = sorted({i for i in ids if i in taken} | {i for i in ids if ids.count(i) > 1})
            if clashing:
                log.error(
                    "routing.catalog.intent_clash",
                    graph=str(graph.ref),
                    intents=clashing,
                    kept=sorted({taken[i] for i in clashing if i in taken}),
                )
                continue
            taken.update((entry.intent, entry.graph) for entry in mine)
            entries.extend(mine)
        return IntentCatalog(entries)
