"""Deterministic LLM_PHRASED validator."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from engine.domain.facts import FactSource, Provenance
from engine.expr.unknown import UNKNOWN, Value
from engine.response.claims import ClaimRules, load_claim_rules
from engine.response.evidence import EvidenceBundle, EvidenceFact, ToolOutcome, ToolOutcomeStatus
from engine.response.tokens import TokenKind
from engine.response.validator import ResponseValidator, UnconfirmedClaim, UngroundedToken

REPO_ROOT = Path(__file__).resolve().parents[2]
CLAIMS = load_claim_rules(REPO_ROOT / "config" / "response" / "claims.en.yaml")
VALIDATOR = ResponseValidator(CLAIMS)
AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
ENTERPRISE = Provenance(source=FactSource.ENTERPRISE, observed_at=AT)


def bundle(*outcomes: ToolOutcome, **facts: Value) -> EvidenceBundle:
    return EvidenceBundle(
        facts=tuple(
            EvidenceFact(path=f"ctx.{k}", value=v, provenance=ENTERPRISE) for k, v in facts.items()
        ),
        tool_outcomes=outcomes,
    )


EVIDENCE = bundle(
    amount=Decimal("123456"),
    due=datetime(2026, 10, 5, tzinfo=UTC),
    usage={"current": 412, "same_month_last_year": 398, "period": "Aug 2026"},
    reference="TXN-88213",
    account="10000006",
)


@pytest.mark.parametrize(
    "text",
    [
        "Your amount is ₹1,23,456.00, due on 05 Oct 2026.",
        "You owe Rs. 123456 by 2026-10-05.",
        "This month shows 412 GPU hours against 398 GPU hours in Aug 2026.",
        "Reference TXN-88213 is linked to account 10000006.",
        "The due date is October 5, 2026 and the total is ₹123,456.",
        "Your usage is in line with the seasonal pattern.",
    ],
)
def test_text_grounded_in_evidence_is_valid(text: str) -> None:
    report = VALIDATOR.validate(text, EVIDENCE)
    assert report.is_valid, report.problems


def test_an_invented_amount_is_rejected() -> None:
    report = VALIDATOR.validate("Your amount is ₹1,23,500.00, due 05 Oct 2026.", EVIDENCE)
    assert not report.is_valid
    assert report.problems == (UngroundedToken(TokenKind.NUMBER, "₹1,23,500.00"),)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("It is due on 06 Oct 2026.", TokenKind.DATE),
        ("Your reference is TXN-99999.", TokenKind.ID),
        ("Usage rose by 14 GPU hours.", TokenKind.NUMBER),
        ("Call us before 5 pm.", TokenKind.TIME),
        ("This covers September 2026.", TokenKind.MONTH),
    ],
)
def test_invented_dates_ids_numbers_times_are_rejected(text: str, kind: TokenKind) -> None:
    report = VALIDATOR.validate(text, EVIDENCE)
    assert [p.kind for p in report.problems if isinstance(p, UngroundedToken)] == [kind]


def test_a_claim_without_a_confirmed_result_is_rejected() -> None:
    report = VALIDATOR.validate("Your restart was successful, a note is on its way.", EVIDENCE)
    assert [p.claim_id for p in report.problems if isinstance(p, UnconfirmedClaim)] == ["restarted"]


def test_a_claim_with_only_a_pending_or_unknown_outcome_is_rejected() -> None:
    for status in (ToolOutcomeStatus.PENDING, ToolOutcomeStatus.UNKNOWN, ToolOutcomeStatus.FAILED):
        evidence = bundle(
            ToolOutcome(
                operation="instances.get_operation", status=status, result={"status": "SUCCEEDED"}
            )
        )
        assert not VALIDATOR.validate("Your instance has restarted.", evidence).is_valid


def test_a_claim_needs_the_matching_result_value() -> None:
    pending = bundle(
        ToolOutcome(
            operation="instances.get_operation",
            status=ToolOutcomeStatus.CONFIRMED,
            result={"status": "PENDING"},
        )
    )
    assert not VALIDATOR.validate("Your instance is back online.", pending).is_valid


def test_a_claim_needs_a_matching_operation() -> None:
    other = bundle(ToolOutcome(operation="accounts.find", status=ToolOutcomeStatus.CONFIRMED))
    assert not VALIDATOR.validate("The restart is complete, thank you.", other).is_valid


def test_a_confirmed_matching_outcome_supports_the_claim() -> None:
    confirmed = bundle(
        ToolOutcome(
            operation="instances.get_operation",
            status=ToolOutcomeStatus.CONFIRMED,
            result={"status": "SUCCEEDED"},
        ),
        amount=Decimal("1500"),
    )
    report = VALIDATOR.validate(
        "Restart completed: ₹1,500.00 worth of work is back online.", confirmed
    )
    assert report.is_valid, report.problems


def test_confirmed_results_count_as_evidence_values() -> None:
    report = bundle(
        ToolOutcome(
            operation="instances.get_operation",
            status=ToolOutcomeStatus.CONFIRMED,
            result={"status": "SUCCEEDED", "report_no": "RC-7781"},
        )
    )
    assert VALIDATOR.validate("Restarted. Your report number is RC-7781.", report).is_valid


def test_claim_phrases_match_whole_words_only() -> None:
    assert VALIDATOR.validate(
        "We autorestarted nothing; the note is unreopened.", EVIDENCE
    ).is_valid


def test_negated_claims_are_still_checked_biased_to_reject() -> None:
    assert not VALIDATOR.validate("It has not restarted yet.", EVIDENCE).is_valid


def test_timedelta_evidence_supports_its_whole_units() -> None:
    evidence = bundle(window=timedelta(hours=24))
    assert VALIDATOR.validate("We will update you within 24 hours.", evidence).is_valid


def test_summary_never_contains_token_text() -> None:
    report = VALIDATOR.validate("Restarted for ₹99 with reference ZZ-1234.", EVIDENCE)
    assert report.summary() == {"ungrounded": ["ID", "NUMBER"], "unconfirmed_claims": ["restarted"]}


def test_empty_rules_check_only_grounding() -> None:
    validator = ResponseValidator(ClaimRules())
    assert validator.validate("Your instance has restarted.", EVIDENCE).is_valid


def test_bundle_from_values_drops_unknown_facts_and_builds_a_payload() -> None:
    built = EvidenceBundle.from_values(
        {"ctx.a": Decimal("5"), "ctx.b": UNKNOWN}, provenance=ENTERPRISE
    )
    assert [fact.path for fact in built.facts] == ["ctx.a"]
    assert built.as_payload() == {
        "facts": {"ctx.a": "5"},
        "confirmed_outcomes": [],
        "reason_codes": [],
        "traversal_status": None,
    }
    assert not VALIDATOR.validate("That is 6.", built).is_valid
