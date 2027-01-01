"""Registry of linter rules: pure functions `(LintContext) -> list[Diagnostic]` by code."""

from collections.abc import Callable
from dataclasses import dataclass

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext

type RuleFunction = Callable[[LintContext], list[Diagnostic]]


@dataclass(frozen=True, slots=True)
class LintRule:
    code: str
    title: str
    check: RuleFunction


_RULES: dict[str, LintRule] = {}


def lint_rule(code: str, title: str) -> Callable[[RuleFunction], RuleFunction]:
    def register(check: RuleFunction) -> RuleFunction:
        if code in _RULES:
            raise ValueError(f"lint rule {code} is already registered")
        _RULES[code] = LintRule(code, title, check)
        return check

    return register


def rules() -> list[LintRule]:
    return [_RULES[code] for code in sorted(_RULES)]


def run_rules(context: LintContext) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for rule in rules():
        diagnostics.extend(rule.check(context))
    return diagnostics
