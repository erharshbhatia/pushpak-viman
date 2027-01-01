"""`POST /v1/builder/translate`: Gemini drafts translations of message texts for the author to
review before saving (`TranslationService`). Local only, like every builder route;
422 `REFUSED` without `GOOGLE_API_KEY`, for a request out of bounds, or when the model
returns nothing usable (retry). Nothing is stored."""

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from engine.application.builder.results import Refused
from engine.application.builder.translation import (
    MAX_TARGETS,
    MAX_TEXT_CHARS,
    MAX_TEXTS,
    TranslateRequest,
)
from engine.entrypoints.api.builder.common import DEFAULT_ACTOR, WRITE, Actor, BuilderServices
from engine.entrypoints.api.problems import failure


class TranslateIn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    texts: list[str] = Field(min_length=1, max_length=MAX_TEXTS)
    """Message texts in the source language; `{{ … }}` placeholders and their filters are
    kept as they are in every draft."""
    source: str = Field(alias="from", min_length=2, max_length=35, examples=["en"])
    """The texts' language (BCP 47)."""
    to: list[str] = Field(min_length=1, max_length=MAX_TARGETS, examples=[["hi", "bn"]])
    """The languages to draft (BCP 47), the source excluded."""


class TranslationProblemOut(BaseModel):
    language: str
    index: int
    """The text's position in `texts`."""
    reason: str


class TranslateOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source: str = Field(alias="from")
    """The texts' language, as sent."""
    translations: dict[str, list[str | None]]
    """Per target language, one draft per text in order; null where `problems` says why."""
    problems: list[TranslationProblemOut]
    model: str
    """The model that drafted them (for the author's information)."""


def add_translate_routes(router: APIRouter, services: BuilderServices) -> None:
    translation = services.translation

    @router.post(
        "/translate",
        summary="Draft translations of message texts (Gemini); nothing is stored",
        response_model=TranslateOut,
        responses=WRITE,
        description=(
            f"At most {MAX_TEXTS} texts of {MAX_TEXT_CHARS} characters and {MAX_TARGETS} "
            "target languages. The author reviews each draft before saving the graph."
        ),
    )
    async def translate(body: TranslateIn, actor: Actor = DEFAULT_ACTOR) -> TranslateOut | Response:
        result = await translation.translate(
            TranslateRequest(texts=tuple(body.texts), source=body.source, targets=tuple(body.to)),
            actor=actor,
        )
        if isinstance(result, Refused):
            return failure(result)
        return TranslateOut(
            source=result.source,
            translations={lang: list(drafts) for lang, drafts in result.translations.items()},
            problems=[
                TranslationProblemOut(language=p.language, index=p.index, reason=p.reason)
                for p in result.problems
            ],
            model=result.model,
        )
