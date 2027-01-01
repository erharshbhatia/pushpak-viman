"""Router and intent catalog over the registry's active root graphs."""

from pathlib import Path
from uuid import uuid4

from connectors_gpucloud.extension import install as install_gpucloud
from engine.conversation.messages import load_messages
from engine.conversation.replies import Replies
from engine.domain.contact import ContactChannel, contact_channel_of
from engine.domain.conversation import ContactInfo
from engine.graph.vocabulary import InMemoryVocabulary
from engine.routing.catalog import IntentCatalog, IntentEntry, localized_label
from engine.routing.router import Router, WholeCatalogRetriever, is_eligible
from engine.settings import ConversationSettings
from tests.conversation.carry_vocabulary import ENTRIES, install
from tests.conversation.harness import REPO
from tests.graph_fixtures import load_registry

GRAPHS = Path(__file__).parent / "fixtures" / "graphs"
SHIPPED_GRAPHS = Path(__file__).parents[2] / "graphs"
CARRY = Path(__file__).parent / "fixtures" / "carry_graphs"


def test_catalog_has_one_entry_per_root_intent_with_its_graph() -> None:
    catalog = IntentCatalog.from_graphs(load_registry(GRAPHS).active_roots())
    entry = catalog.get("TOY_PAY")
    assert entry is not None
    assert (entry.graph, entry.title) == ("toy_pay@1", "Toy payment")
    assert {e.intent for e in catalog.entries()} == {
        "TOY_PAY",
        "TOY_EXPLAIN",
        "TOY_ALARM",
        "TOY_PERSON",
    }


def test_router_selects_eligible_graphs_and_builds_the_menu_from_buttons() -> None:
    router = Router(IntentCatalog.from_graphs(load_registry(GRAPHS).active_roots()))
    assert router.select("TOY_PAY", channel=ContactChannel.CLI) is not None
    assert router.select("NOPE", channel=ContactChannel.CLI) is None
    assert router.select("TOY_PAY", channel=ContactChannel.WHATSAPP) is None
    assert [e.intent for e in router.menu(channel=ContactChannel.CLI)] == ["TOY_EXPLAIN", "TOY_PAY"]
    assert (
        len(
            WholeCatalogRetriever(router.catalog).candidates(
                "x", channel=ContactChannel.CLI, limit=2
            )
        )
        == 2
    )


def test_the_catalog_resolves_each_menu_label_for_its_language() -> None:
    """The conversation language, else `en`, else the graph title."""
    roots = load_registry(GRAPHS).active_roots()
    english = IntentCatalog.from_graphs(roots)
    hindi = IntentCatalog.from_graphs(roots, language="hi")
    bengali = IntentCatalog.from_graphs(roots, language="bn")

    def label(catalog: IntentCatalog, intent: str) -> str:
        entry = catalog.get(intent)
        assert entry is not None
        assert entry.label is not None
        return entry.label

    assert label(english, "TOY_EXPLAIN") == "Explain it to me"
    assert label(hindi, "TOY_EXPLAIN") == "मुझे समझाइए"
    assert label(bengali, "TOY_EXPLAIN") == "Explain it to me"
    assert label(english, "TOY_PAY") == "Toy payment"


def test_a_blank_menu_label_counts_as_absent() -> None:
    assert localized_label({"en": "  ", "hi": "Server  band"}, "hi") == "Server band"
    assert localized_label({"en": "  "}, "hi") is None
    assert localized_label({}, "en") is None


def test_the_shipped_graphs_serve_the_catalog_and_the_default_special_graphs() -> None:
    """`graphs/`: every catalog intent routes to a root graph, and the graphs the conversation
    settings name for safety and human requests exist (the handoff graph as a subgraph root)."""
    graphs = load_registry(SHIPPED_GRAPHS, extension_hooks=[install_gpucloud])
    entries = list(IntentCatalog.from_graphs(graphs.active_roots()).entries())
    assert len(entries) > 1
    for entry in entries:
        served = graphs.get(entry.graph)
        assert served is not None, entry.intent
        assert served.is_root, entry.intent
    defaults = ConversationSettings()
    emergency = graphs.get(defaults.emergency_graph)
    assert emergency is not None
    assert defaults.emergency_graph in {entry.graph for entry in entries}
    handoff = graphs.get(defaults.handoff_graph)
    assert handoff is not None
    assert not handoff.is_root


def _entry(*channels: str) -> IntentEntry:
    return IntentEntry(
        intent="PAY",
        description="",
        graph="pay@1",
        graph_id="pay",
        title="Pay",
        channels=frozenset(channels),
    )


def test_eligibility_is_by_contact_channel_whatever_the_adapter_is_called() -> None:
    """A web contact reached through an adapter named `webchat` is still a WEB contact, so a
    graph with `requires.channels: [WEB, ...]` serves it (the adapter name is not compared)."""
    web_on_webchat = ContactInfo(
        id=uuid4(), channel="webchat", contact_channel=ContactChannel.WEB, user_key="u1"
    )
    assert web_on_webchat.routing_channel() is ContactChannel.WEB
    assert is_eligible(_entry("WEB", "WHATSAPP", "CLI"), web_on_webchat.routing_channel())
    assert is_eligible(_entry("web"), ContactChannel.WEB)
    assert not is_eligible(_entry("WHATSAPP"), ContactChannel.WEB)


def test_a_state_saved_before_the_contact_channel_was_recorded_routes_by_its_adapter_name() -> None:
    legacy_web = ContactInfo(id=uuid4(), channel="web", user_key="u1")
    legacy_unknown = ContactInfo(id=uuid4(), channel="webchat", user_key="u1")
    assert legacy_web.routing_channel() is ContactChannel.WEB
    assert legacy_unknown.routing_channel() is None
    assert contact_channel_of("whatsapp") is ContactChannel.WHATSAPP
    # unknown contact channel: only graphs that name no channels serve it
    assert is_eligible(_entry(), None)
    assert not is_eligible(_entry("WEB"), None)


def test_catalog_lists_the_names_each_intent_accepts_with_their_meaning() -> None:
    """`IntentEntry.accepts` comes from the graph's `accepts` and the vocabulary;
    a graph whose names drifted from the vocabulary accepts nothing."""
    roots = load_registry(CARRY, extension_hooks=[install]).active_roots()
    vocabulary = InMemoryVocabulary(ENTRIES)

    catalog = IntentCatalog.from_graphs(roots, vocabulary=vocabulary)
    without = IntentCatalog.from_graphs(roots)
    drifted = IntentCatalog.from_graphs(roots, vocabulary=InMemoryVocabulary(ENTRIES[:1]))

    statement = catalog.get("TOY_STATEMENT")
    assert statement is not None
    assert statement.accepts == ("acct", "period")
    assert statement.accept_descriptions == (ENTRIES[0].description, "which period")
    link = catalog.get("TOY_LINK")
    assert link is not None
    assert link.accepts == ()
    assert {e.accepts for e in without.entries()} == {()}
    usage = drifted.get("TOY_USAGE")
    assert usage is not None
    assert usage.accepts == ("acct",)
    drifted_statement = drifted.get("TOY_STATEMENT")
    assert drifted_statement is not None
    assert drifted_statement.accepts == ()


def _intent(intent: str, *, buttons: tuple[str, ...] = (), label: str | None = None) -> IntentEntry:
    return IntentEntry(
        intent=intent,
        description="",
        graph=f"{intent.lower()}@1",
        graph_id=intent.lower(),
        title=f"Internal {intent} workflow",
        buttons=buttons,
        menu_label=label,
    )


def test_a_workflow_title_is_a_choice_label_only_where_its_author_put_it_on_the_menu() -> None:
    """An intent off the menu with no menu label showed its graph title
    ("Region Finder") as a clarify button. Its label is now its menu label; an intent on the
    menu (it declares a menu button) keeps its title as the menu shows it; any other has none."""
    assert _intent("A", label="Find a region").label == "Find a region"
    assert _intent("B", buttons=("menu.b",)).label == "Internal B workflow"
    assert _intent("C").label is None


def test_a_clarification_never_offers_an_intent_without_a_label() -> None:
    replies = Replies(load_messages(REPO / "config" / "conversation"))
    offered = replies.clarify(
        [(uuid4(), "Find a region"), (uuid4(), None)],
        [_intent("B", buttons=("menu.b",)), _intent("C")],
    )
    assert [c.label for c in offered.choices] == ["Find a region", "Internal B workflow"]
