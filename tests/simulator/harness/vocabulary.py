"""Test-only vocabulary for `start_input_graphs/`, beside the tenant's own: none of these holds
the confirmed customer, because at most one entry does and the tenant's `account_id` is it."""

from engine.graph.extensions import GraphExtensions
from engine.graph.vocabulary import VocabularyEntry

ENTRIES = (
    VocabularyEntry(
        name="customer_ref", type="string", description="the customer reference", pii=True
    ),
    VocabularyEntry(name="period", type="enum[CURRENT, PREVIOUS]", description="which period"),
)


def install(extensions: GraphExtensions) -> None:
    for entry in ENTRIES:
        extensions.vocabulary.register(entry)
