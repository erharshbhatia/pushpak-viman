"""A test-only vocabulary the runtime harness registers for its fixture graphs."""

from engine.graph.extensions import GraphExtensions
from engine.graph.vocabulary import VocabularyEntry

ENTRIES = (
    VocabularyEntry(
        name="customer_ref",
        type="string",
        description="the customer reference",
        pii=True,
        holds_confirmed_customer=True,
    ),
    VocabularyEntry(name="period", type="enum[CURRENT, PREVIOUS]", description="which period"),
    VocabularyEntry(name="account_id", type="string", description="a verified account id"),
)


def install_test_vocabulary(extensions: GraphExtensions) -> None:
    for entry in ENTRIES:
        extensions.vocabulary.register(entry)
