"""A test-only vocabulary for the start-input graphs in `fixtures/carry_graphs`:
`acct` holds the confirmed customer reference (scheme `ref`, so it holds the bare id)."""

from engine.graph.extensions import GraphExtensions
from engine.graph.vocabulary import VocabularyEntry

HOOK = "tests.conversation.carry_vocabulary:install"
ENTRIES = (
    VocabularyEntry(
        name="acct",
        type="string",
        description="the customer's 4-digit reference, as they wrote it",
        pii=True,
        holds_confirmed_customer=True,
        customer_scheme="ref",
    ),
    VocabularyEntry(name="period", type="enum[CURRENT, PREVIOUS]", description="which period"),
)


def install(extensions: GraphExtensions) -> None:
    for entry in ENTRIES:
        extensions.vocabulary.register(entry)
