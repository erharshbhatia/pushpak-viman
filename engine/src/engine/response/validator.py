"""The deterministic validator for `LLM_PHRASED` text (graph-format §8).

Two checks, no model:

1. **Grounding.** Every date, month, time, number/amount, and identifier in the text must
   appear (canonically, see `engine.response.tokens`) among the evidence bundle's values.
2. **Claims.** Any completed-state phrase from the configured claim rules ("paid",
   "registered", "scheduled", …) needs a `CONFIRMED` tool outcome of a matching operation.

Any problem means the caller sends the response's fallback template instead. The check is
biased to reject: a negated claim ("not yet …") also needs confirmation or falls back.
"""

from dataclasses import dataclass

from engine.response.claims import ClaimRules
from engine.response.evidence import EvidenceBundle
from engine.response.tokens import TokenKind, canonical_values, tokens_in


@dataclass(frozen=True, slots=True)
class UngroundedToken:
    """A consequential token in the text that no evidence value supports."""

    kind: TokenKind
    text: str


@dataclass(frozen=True, slots=True)
class UnconfirmedClaim:
    """A completed-state phrase without a confirmed outcome of a matching operation."""

    claim_id: str
    phrase: str


type ValidationProblem = UngroundedToken | UnconfirmedClaim


@dataclass(frozen=True, slots=True)
class ValidationReport:
    problems: tuple[ValidationProblem, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.problems

    def summary(self) -> dict[str, list[str]]:
        """Problem kinds and claim ids for logs; never the token text (it may be PII)."""
        return {
            "ungrounded": sorted(
                {p.kind.value for p in self.problems if isinstance(p, UngroundedToken)}
            ),
            "unconfirmed_claims": sorted(
                {p.claim_id for p in self.problems if isinstance(p, UnconfirmedClaim)}
            ),
        }


class ResponseValidator:
    """Validates model-phrased text against an evidence bundle. Stateless after construction;
    safe to share."""

    def __init__(self, claims: ClaimRules) -> None:
        self._claims = tuple((rule, rule.pattern()) for rule in claims.claims)

    def validate(self, text: str, bundle: EvidenceBundle) -> ValidationReport:
        problems: list[ValidationProblem] = []
        problems.extend(self._ungrounded(text, bundle))
        problems.extend(self._unconfirmed(text, bundle))
        return ValidationReport(tuple(problems))

    @staticmethod
    def _ungrounded(text: str, bundle: EvidenceBundle) -> list[UngroundedToken]:
        supported = canonical_values(bundle.leaf_values())
        return [
            UngroundedToken(token.kind, token.text)
            for token in tokens_in(text)
            if (token.kind, token.canonical) not in supported
        ]

    def _unconfirmed(self, text: str, bundle: EvidenceBundle) -> list[UnconfirmedClaim]:
        confirmed = bundle.confirmed()
        problems: list[UnconfirmedClaim] = []
        for rule, pattern in self._claims:
            match = pattern.search(text)
            if match is not None and not rule.is_supported(confirmed):
                problems.append(UnconfirmedClaim(rule.id, match.group(0)))
        return problems
