"""The safety screen's lexicon layer.

The reading model looks for danger in every typed turn; when no model answered, the rules decide
by this screen, which never calls a model. Lexicons are configuration, one file per language
(`config/safety/lexicon.<lang>.yaml`), owned and approved by whoever runs the deployment:

```yaml
language: en
version: 1
categories:
  fire: [smoke, "burning smell", spark*]     # `*` at the end of a word = any suffix
```

Matching is biased toward recall: text and phrases get the same normalization (Unicode NFKC,
case-folded, accents and punctuation removed, letter runs collapsed so "fiiire" reads as
"fire"), then phrases match on word boundaries with flexible whitespace. Every loaded
language is screened on every turn, because customers mix languages and scripts.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml import YAML

_REPEATS = re.compile(r"(\w)\1+")
# Indic scripts (Devanagari to Sinhala) write vowels and conjuncts as marks, which are not
# `\w`. They are part of the word: without them Hindi "aage" (ahead) would read as "aag" (fire).
_INDIC = "\u0900-\u0dff"
_WORD_CHAR = rf"[\w{_INDIC}]"
_NON_WORD = re.compile(rf"(?:[^\w{_INDIC}]|_)+")
_LATIN_ACCENTS = re.compile("[\u0300-\u036f]")


class SafetyLexicon(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    language: str = Field(min_length=2)
    version: int = Field(ge=1)
    categories: dict[str, tuple[str, ...]] = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class SafetyMatch:
    language: str
    category: str
    phrase: str


@dataclass(frozen=True, slots=True)
class SafetyResult:
    matched: tuple[SafetyMatch, ...] = ()

    @property
    def hazard(self) -> bool:
        return bool(self.matched)


@dataclass(frozen=True, slots=True)
class _CompiledPhrase:
    match: SafetyMatch
    pattern: re.Pattern[str]


class SafetyScreen:
    """Screens text against every loaded lexicon. Pure and thread-safe after construction."""

    def __init__(self, lexicons: Iterable[SafetyLexicon]) -> None:
        self._phrases = tuple(
            _CompiledPhrase(SafetyMatch(lexicon.language, category, phrase), _compile(phrase))
            for lexicon in lexicons
            for category, phrases in lexicon.categories.items()
            for phrase in phrases
        )
        if not self._phrases:
            raise ValueError("the safety screen needs at least one lexicon phrase")

    @property
    def languages(self) -> frozenset[str]:
        return frozenset(phrase.match.language for phrase in self._phrases)

    def screen(self, text: str) -> SafetyResult:
        """Every lexicon phrase found in `text` (empty result: no hazard). Never raises on
        customer input."""
        normalized = normalize(text)
        if not normalized:
            return SafetyResult()
        return SafetyResult(
            tuple(p.match for p in self._phrases if p.pattern.search(normalized) is not None)
        )


def normalize(text: str) -> str:
    """Case-folded words without Latin accents or punctuation, repeated letters collapsed.
    The marks of Indic scripts are kept: they are letters, not accents."""
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    stripped = unicodedata.normalize("NFC", _LATIN_ACCENTS.sub("", decomposed))
    words = _NON_WORD.sub(" ", stripped)
    return " ".join(_REPEATS.sub(r"\1", words).split())


def load_lexicon(path: Path) -> SafetyLexicon:
    """Parse one lexicon file; raises `pydantic.ValidationError` if malformed (a startup
    configuration fault)."""
    return SafetyLexicon.model_validate(YAML(typ="safe").load(path.read_text(encoding="utf-8")))


def load_safety_screen(directory: Path) -> SafetyScreen:
    """A screen over every `lexicon.*.yaml` in `directory`."""
    paths = sorted(directory.glob("lexicon.*.yaml"))
    if not paths:
        raise FileNotFoundError(f"no safety lexicons (lexicon.*.yaml) in {directory}")
    return SafetyScreen(load_lexicon(path) for path in paths)


def _compile(phrase: str) -> re.Pattern[str]:
    words = phrase.split()
    parts = []
    for word in words:
        wildcard = word.endswith("*")
        core = normalize(word.rstrip("*"))
        if not core:
            raise ValueError(f"safety phrase {phrase!r} has an empty word")
        parts.append(re.escape(core) + (f"{_WORD_CHAR}*" if wildcard else ""))
    return re.compile(f"(?<!{_WORD_CHAR})" + r"\s+".join(parts) + f"(?!{_WORD_CHAR})")
