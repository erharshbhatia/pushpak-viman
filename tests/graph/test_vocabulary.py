"""The shared vocabulary of start inputs and offers."""

import pytest

from engine.bootstrap import build_graph_validation_env
from engine.graph.compiled import GraphRef
from engine.graph.extensions import GraphExtensions
from engine.graph.vocabulary import (
    InMemoryVocabulary,
    VocabularyEntry,
    VocabularyError,
    vocabulary_mismatch,
)
from tests.graph_fixtures import load_registry
from tests.runtime.harness import CARRIED
from tests.runtime.vocabulary import ENTRIES, install_test_vocabulary

REF = VocabularyEntry(
    name="customer_ref", type="string", description="the account", holds_confirmed_customer=True
)
MONTH = VocabularyEntry(name="period", type="enum[CURRENT, PREVIOUS]", description="which one")


def test_registers_and_reads_entries_by_name() -> None:
    vocabulary = InMemoryVocabulary([MONTH, REF])

    assert vocabulary.get("period") == MONTH
    assert vocabulary.get("missing") is None
    assert [e.name for e in vocabulary.entries()] == ["customer_ref", "period"]
    assert vocabulary.confirmed_customer_entry() == REF


def test_the_same_entry_twice_is_fine_but_a_retype_is_refused() -> None:
    vocabulary = InMemoryVocabulary([MONTH])
    vocabulary.register(MONTH)

    with pytest.raises(VocabularyError, match="registered differently"):
        vocabulary.register(VocabularyEntry(name="period", type="string", description="x"))


def test_at_most_one_entry_holds_the_confirmed_customer_reference() -> None:
    vocabulary = InMemoryVocabulary([REF])
    other = VocabularyEntry(
        name="other_ref", type="string", description="x", holds_confirmed_customer=True
    )

    with pytest.raises(VocabularyError, match="already holds"):
        vocabulary.register(other)


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        (VocabularyEntry(name="x", type="strng", description="d"), "unknown type"),
        (VocabularyEntry(name="x", type="acme.Account", description="d"), "record type"),
        (VocabularyEntry(name="x", type="list<acme.Account>", description="d"), "record type"),
        (VocabularyEntry(name="Bad", type="string", description="d"), "lower case"),
        (VocabularyEntry(name="x", type="string", description=" "), "description"),
        (
            VocabularyEntry(name="x", type="int", description="d", holds_confirmed_customer=True),
            "must have type 'string'",
        ),
        (
            VocabularyEntry(name="x", type="string", description="d", customer_scheme="acct"),
            "only the entry holding",
        ),
        (
            VocabularyEntry(
                name="x",
                type="string",
                description="d",
                holds_confirmed_customer=True,
                customer_scheme="Acct:",
            ),
            "customer_scheme must be",
        ),
    ],
)
def test_refuses_an_entry_that_is_not_a_plain_typed_value(
    entry: VocabularyEntry, problem: str
) -> None:
    with pytest.raises(VocabularyError, match=problem):
        InMemoryVocabulary([entry])


def test_extension_hooks_fill_the_vocabulary_the_validator_reads() -> None:
    def hook(extensions: GraphExtensions) -> None:
        extensions.vocabulary.register(MONTH)

    env = build_graph_validation_env(extension_hooks=[hook])

    assert env.vocabulary.get("period") == MONTH


def test_vocabulary_mismatch_names_accepts_the_vocabulary_no_longer_types_the_same() -> None:
    """The catalog and the fill both skip a graph whose names drifted."""
    registry = load_registry(CARRIED, extension_hooks=[install_test_vocabulary])
    spec = registry.require(GraphRef("carried", 1)).spec
    retyped = VocabularyEntry(name="period", type="string", description="which one")

    assert vocabulary_mismatch(spec, InMemoryVocabulary(ENTRIES)) == ()
    assert vocabulary_mismatch(spec, InMemoryVocabulary(ENTRIES[:1])) == ("period", "account_id")
    assert vocabulary_mismatch(spec, InMemoryVocabulary([ENTRIES[0], retyped, ENTRIES[2]])) == (
        "period",
    )
