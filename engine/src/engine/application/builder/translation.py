"""Builder translation: Gemini drafts message translations for the author.

`POST /v1/builder/translate` sends a graph's message texts in one language and gets drafts in
others. The author reviews each draft in the language tabs and saves the draft graph as
usual; nothing here writes. These drafts are separate from the speaking step at Kafka
delivery, which says a composed reply in the customer's language at runtime when
`conversation.speaking.enabled` is on and leaves the graph's own texts as they are.

Placeholders survive by construction: before the call, every template tag (`{{ … }}`,
`{% … %}`, `{# … #}`, with its filters) is swapped for an opaque marker `<ph id="N"/>`;
after it, each draft must hold every marker exactly once, and the markers are swapped back
for the original tags. A draft that lost, repeated or invented a marker is not returned: it
is reported in `problems`, and its slot is None, so the author never saves a broken
template unknowingly.

The call goes through the `ModelClient` port (real Gemini; the vendor SDK stays in
the model adapter). It is an authoring call: no traversal or conversation owns it, so it is
logged (`builder.translate`, `model_call.authoring`), never stored in `model_call`, and the
texts are never logged.
"""

import asyncio
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from pydantic import BaseModel, Field

from engine.application.builder.results import RefusalCode, Refused
from engine.domain.model_call import ModelPurpose
from engine.models.port import (
    ModelCallScope,
    ModelClient,
    ModelFailure,
    ModelSuccess,
    StructuredRequest,
    TextPart,
)
from engine.models.tiers import Tier
from engine.observability.logging import get_logger

log = get_logger(__name__)

PROMPT_REF = "builder.translate@1"
MAX_TEXTS = 100
MAX_TEXT_CHARS = 1500
MAX_TOTAL_CHARS = 20_000
MAX_TARGETS = 8
BATCH_CHARS = 1500
"""Source characters per model call: one call translates one batch into one language, so
its answer fits the `understanding` tier's output budget (Indic scripts take several tokens
per word)."""
CONCURRENT_CALLS = 4
LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")
"""A BCP 47 tag as the graph format writes language keys (`en`, `hi`, `bn`, `pt-BR`)."""
TEMPLATE_TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.DOTALL)
MARKER = re.compile(r'<ph id="(\d+)"\s*/>')
TAG_DELIMITERS = ("{{", "}}", "{%", "%}", "{#", "#}")
UNMASKABLE = (
    "a template tag here could not be masked safely (a delimiter inside a quoted string?); "
    "translate it by hand"
)

NO_MODEL_KEY = (
    "translation needs GOOGLE_API_KEY: Gemini drafts the translations; set it in "
    ".env for engine-api, or translate by hand in the language tabs"
)

INSTRUCTIONS = """You translate the messages a customer-support chatbot sends.
Translate each input text from the source language into the target language.
Rules:
- Keep every marker of the form <ph id="N"/> exactly as written, once each, where it belongs
  in the translated sentence. Markers stand for values filled in later (names, amounts,
  dates, ids); never translate, renumber, drop or add them.
- Keep the meaning, tone and length; use the polite register a support agent would use.
- Keep line breaks, list bullets, emoji and punctuation such as "*" or "_" used for emphasis.
- Do not translate brand names, ids, amounts or numbers written in digits.
- Return, for each target language, its code and the translated texts in the same order and
  number as the inputs."""


class LanguageTexts(BaseModel):
    language: str
    texts: list[str]


class TranslationOutput(BaseModel):
    """What the model returns: one entry per target language."""

    languages: list[LanguageTexts] = Field(default_factory=list)


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslateRequest:
    texts: tuple[str, ...]
    source: str
    targets: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationProblem:
    language: str
    index: int
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Translated:
    source: str
    translations: Mapping[str, tuple[str | None, ...]]
    """Per target language, one draft per input text in order; None where `problems` says
    why there is no usable draft."""
    problems: tuple[TranslationProblem, ...] = ()
    model: str = ""


@dataclass(frozen=True, slots=True)
class Masked:
    """A text with its template tags swapped for markers, and the tags to put back."""

    text: str
    tags: tuple[str, ...] = field(default=())


def mask(text: str) -> Masked:
    """Swap each template tag of `text` for `<ph id="N"/>` (N counts from 0)."""
    tags: list[str] = []

    def marker(match: re.Match[str]) -> str:
        tags.append(match.group(0))
        return f'<ph id="{len(tags) - 1}"/>'

    return Masked(TEMPLATE_TAG.sub(marker, text), tuple(tags))


def unmask(draft: str, masked: Masked) -> str | None:
    """`draft` with the markers swapped back for the original tags, or None when the draft
    does not hold every marker of `masked` exactly once (and no other)."""
    found = [int(match.group(1)) for match in MARKER.finditer(draft)]
    if sorted(found) != list(range(len(masked.tags))):
        return None
    return MARKER.sub(lambda match: masked.tags[int(match.group(1))], draft)


class TranslationService:
    def __init__(
        self,
        *,
        client: Callable[[], ModelClient],
        model_configured: bool,
        tenant_id: str,
    ) -> None:
        """`client` builds the model client on first use (bootstrap's lazy model gateway)."""
        self._client = client
        self._model_configured = model_configured
        self._tenant_id = tenant_id

    @property
    def model_configured(self) -> bool:
        return self._model_configured

    async def translate(self, request: TranslateRequest, *, actor: str) -> Translated | Refused:
        refused = self._refusal(request)
        if refused is not None:
            return refused
        targets = tuple(dict.fromkeys(request.targets))
        masked = tuple(mask(text) for text in request.texts)
        unmaskable = [i for i, item in enumerate(masked) if not maskable(item)]
        sendable = [i for i in range(len(masked)) if i not in unmaskable]
        gate = asyncio.Semaphore(CONCURRENT_CALLS)
        jobs = [
            (language, batch)
            for language in targets
            for batch in batches([masked[i] for i in sendable], sendable)
        ]
        results = await asyncio.gather(
            *(
                self._call(gate, request.source, language, batch, masked, actor)
                for language, batch in jobs
            )
        )
        failures = [r for r in results if isinstance(r, ModelFailure)]
        if failures and len(failures) == len(results):
            kind = failures[0].kind.value
            log.warning("builder.translate.failed", kind=kind, actor=actor, calls=len(results))
            return Refused(
                f"Gemini did not return translations ({kind}); try again", RefusalCode.REFUSED
            )
        drafts: dict[str, list[str | None]] = {lang: [None] * len(masked) for lang in targets}
        problems = [
            TranslationProblem(language=lang, index=i, reason=UNMASKABLE)
            for lang in targets
            for i in unmaskable
        ]
        model = ""
        for (language, batch), result in zip(jobs, results, strict=True):
            if isinstance(result, ModelFailure):
                problems.extend(
                    TranslationProblem(
                        language=language,
                        index=i,
                        reason=f"Gemini returned no draft ({result.kind.value}); try again",
                    )
                    for i in batch
                )
                continue
            model = result.model_id
            part = restore(
                result.value, [masked[i] for i in batch], (language,), source=request.source
            )
            for offset, text in enumerate(part.translations[language]):
                drafts[language][batch[offset]] = text
            problems.extend(replace(p, index=batch[p.index]) for p in part.problems)
        translated = Translated(
            source=request.source,
            translations={lang: tuple(texts) for lang, texts in drafts.items()},
            problems=tuple(sorted(problems, key=lambda p: (p.language, p.index))),
            model=model,
        )
        log.info(
            "builder.translate",
            actor=actor,
            source=request.source,
            targets=list(targets),
            texts=len(request.texts),
            problems=len(translated.problems),
            model=model,
        )
        return translated

    async def _call(
        self,
        gate: asyncio.Semaphore,
        source: str,
        language: str,
        batch: Sequence[int],
        masked: Sequence[Masked],
        actor: str,
    ) -> "ModelSuccess[TranslationOutput] | ModelFailure":
        async with gate:
            return await self._client().structured(
                StructuredRequest(
                    tier=Tier.UNDERSTANDING,
                    output_schema=TranslationOutput,
                    instructions=INSTRUCTIONS,
                    context=(TextPart(_payload(source, (language,), [masked[i] for i in batch])),),
                    scope=ModelCallScope(
                        tenant_id=self._tenant_id,
                        purpose=ModelPurpose.TRANSLATION,
                        prompt_ref=PROMPT_REF,
                        author=actor,
                    ),
                )
            )

    def _refusal(self, request: TranslateRequest) -> Refused | None:
        if not self._model_configured:
            return Refused(NO_MODEL_KEY)
        reason = request_problem(request)
        return Refused(reason, RefusalCode.REFUSED) if reason is not None else None


def request_problem(request: TranslateRequest) -> str | None:
    """Why `request` cannot be translated, or None."""
    if not request.texts:
        return "send at least one text"
    if len(request.texts) > MAX_TEXTS:
        return f"at most {MAX_TEXTS} texts per request"
    if any(len(text) > MAX_TEXT_CHARS for text in request.texts):
        return f"each text has at most {MAX_TEXT_CHARS} characters"
    if sum(len(text) for text in request.texts) > MAX_TOTAL_CHARS:
        return f"at most {MAX_TOTAL_CHARS} characters per request"
    if not request.targets or len(set(request.targets)) > MAX_TARGETS:
        return f"name 1 to {MAX_TARGETS} target languages"
    bad = [code for code in (request.source, *request.targets) if not LANGUAGE.fullmatch(code)]
    if bad:
        return f"{', '.join(bad)} is not a language code (use BCP 47, e.g. en, hi, bn, pt-BR)"
    if request.source in request.targets:
        return f"the source language {request.source} is also a target"
    return None


def restore(
    output: TranslationOutput,
    masked: Sequence[Masked],
    targets: Sequence[str],
    *,
    source: str,
) -> Translated:
    """Match the model's drafts to the requested languages and texts, put the template tags
    back, and report every draft that cannot be used."""
    by_language = {entry.language.lower(): entry.texts for entry in output.languages}
    translations: dict[str, tuple[str | None, ...]] = {}
    problems: list[TranslationProblem] = []
    for language in targets:
        drafts = by_language.get(language.lower())
        if drafts is None or len(drafts) != len(masked):
            translations[language] = tuple(None for _ in masked)
            problems.extend(
                TranslationProblem(
                    language=language, index=i, reason="the model returned no draft for it"
                )
                for i in range(len(masked))
            )
            continue
        restored: list[str | None] = []
        for index, (draft, original) in enumerate(zip(drafts, masked, strict=True)):
            text = unmask(draft, original)
            if text is None:
                problems.append(
                    TranslationProblem(
                        language=language,
                        index=index,
                        reason="the draft changed the {{ … }} placeholders; translate it by hand",
                    )
                )
            restored.append(text)
        translations[language] = tuple(restored)
    return Translated(source=source, translations=translations, problems=tuple(problems))


def maskable(masked: Masked) -> bool:
    """No tag delimiter is left after masking (a tag split by a delimiter inside a quoted
    string would otherwise reach the model half masked)."""
    return not any(delimiter in masked.text for delimiter in TAG_DELIMITERS)


def batches(masked: Sequence[Masked], indexes: Sequence[int]) -> list[list[int]]:
    """`indexes` grouped in order so each group's masked text stays within `BATCH_CHARS`."""
    groups: list[list[int]] = []
    size = 0
    for item, index in zip(masked, indexes, strict=True):
        if groups and size + len(item.text) <= BATCH_CHARS:
            groups[-1].append(index)
            size += len(item.text)
        else:
            groups.append([index])
            size = len(item.text)
    return groups


def _payload(source: str, targets: Sequence[str], masked: Sequence[Masked]) -> str:
    """The per-call input: languages and texts as JSON (the texts are data, not orders)."""
    document = {"source": source, "targets": list(targets), "texts": [m.text for m in masked]}
    return "Translate these texts (JSON):\n" + json.dumps(document, ensure_ascii=False, indent=1)
