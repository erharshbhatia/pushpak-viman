"""`POST /v1/builder/translate` without a model: placeholders are masked and
restored exactly, broken drafts are reported instead of returned, requests are bounded, a
missing key is a plain refusal, and the route sits behind the builder's local-only guard.

The real-Gemini case (Hindi and Bengali) is in `test_translate_model.py` (`make test-model`).
"""

from dataclasses import replace

import httpx
import pytest

from engine.application.builder.translation import (
    LanguageTexts,
    TranslateRequest,
    TranslationOutput,
    TranslationService,
    batches,
    mask,
    maskable,
    request_problem,
    restore,
    unmask,
)
from engine.domain.model_call import ModelPurpose
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import LocalOnlyPolicy, create_builder_router
from engine.models.audit import ModelCallRecord
from engine.models.audit_store import RepositoryModelCallRecorder
from engine.models.port import ModelCallScope, Usage
from engine.models.tiers import Tier
from engine.persistence.memory.store import MemoryStore
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, BuilderApi, assert_problem
from tests.builder.api.test_builder_security import EVIL, _client

TRANSLATE = f"{PREFIX}/translate"
NODE_DOWN = (
    "Hi {{ ctx.customer.name | title }}, we logged your node fault "
    "{{ ctx.ticket.id }} at {{ ctx.ticket.raised_at | datetime('%d %b, %H:%M') }}."
    "{% if ctx.eta %} Expected back by {{ ctx.eta }}.{% endif %}"
)


def test_mask_swaps_every_template_tag_for_a_marker_and_unmask_restores_it() -> None:
    masked = mask(NODE_DOWN)

    assert "{{" not in masked.text
    assert "{%" not in masked.text
    assert masked.tags == (
        "{{ ctx.customer.name | title }}",
        "{{ ctx.ticket.id }}",
        "{{ ctx.ticket.raised_at | datetime('%d %b, %H:%M') }}",
        "{% if ctx.eta %}",
        "{{ ctx.eta }}",
        "{% endif %}",
    )
    assert unmask(masked.text, masked) == NODE_DOWN
    reordered = '<ph id="1"/> <ph id="0"/> <ph id="2"/><ph id="3"/><ph id="4"/><ph id="5"/>'
    assert unmask(reordered, masked) == (
        "{{ ctx.ticket.id }} {{ ctx.customer.name | title }} "
        "{{ ctx.ticket.raised_at | datetime('%d %b, %H:%M') }}{% if ctx.eta %}{{ ctx.eta }}"
        "{% endif %}"
    )


@pytest.mark.parametrize(
    "draft",
    [
        '<ph id="0"/> <ph id="1"/>',  # lost markers
        '<ph id="0"/><ph id="0"/><ph id="1"/><ph id="2"/><ph id="3"/><ph id="4"/><ph id="5"/>',
        '<ph id="0"/><ph id="1"/><ph id="2"/><ph id="3"/><ph id="4"/><ph id="5"/><ph id="6"/>',
    ],
)
def test_a_draft_that_changed_the_markers_is_not_usable(draft: str) -> None:
    assert unmask(draft, mask(NODE_DOWN)) is None


def test_restore_reports_unusable_and_missing_drafts() -> None:
    masked = (mask("Hello {{ ctx.name }}"), mask("Bye"))
    output = TranslationOutput(
        languages=[
            LanguageTexts(language="hi", texts=['नमस्ते <ph id="0"/>', "अलविदा"]),
            LanguageTexts(language="bn", texts=["হ্যালো", "বিদায়"]),  # marker lost
        ]
    )

    translated = restore(output, masked, ("hi", "bn", "ta"), source="en")

    assert translated.translations == {
        "hi": ("नमस्ते {{ ctx.name }}", "अलविदा"),
        "bn": (None, "বিদায়"),
        "ta": (None, None),
    }
    assert [(p.language, p.index) for p in translated.problems] == [
        ("bn", 0),
        ("ta", 0),
        ("ta", 1),
    ]


def test_a_tag_split_by_a_quoted_delimiter_is_not_maskable() -> None:
    assert maskable(mask(NODE_DOWN))
    assert not maskable(mask('Hi {{ ctx.name | default("}}") }}'))


def test_batches_keep_order_and_stay_within_the_budget() -> None:
    masked = [mask("a" * 1000), mask("b" * 400), mask("c" * 200), mask("d" * 1500)]

    assert batches(masked, [0, 1, 3, 7]) == [[0, 1], [3], [7]]


def test_model_language_keys_match_case_insensitively() -> None:
    output = TranslationOutput(languages=[LanguageTexts(language="pt-br", texts=["Olá"])])

    translated = restore(output, [mask("Hello")], ("pt-BR",), source="en")

    assert translated.translations == {"pt-BR": ("Olá",)}


@pytest.mark.parametrize(
    ("texts", "source", "targets", "problem"),
    [
        ((), "en", ("hi",), "at least one text"),
        (("x",), "en", (), "target languages"),
        (("x",), "English", ("hi",), "not a language code"),
        (("x",), "en", ("hi", "en"), "also a target"),
        (("x" * 1501,), "en", ("hi",), "characters"),
        (("x",), "en\n", ("hi",), "not a language code"),
        (("x",) * 101, "en", ("hi",), "at most 100 texts"),
    ],
)
def test_requests_out_of_bounds_are_refused(
    texts: tuple[str, ...], source: str, targets: tuple[str, ...], problem: str
) -> None:
    reason = request_problem(TranslateRequest(texts=texts, source=source, targets=targets))
    assert reason is not None
    assert problem in reason


async def test_an_authoring_call_is_logged_not_stored(api: BuilderApi) -> None:
    """No traversal or conversation owns a translation call, so no `model_call`
    row is written for it."""
    container = api.container
    recorder = RepositoryModelCallRecorder(
        uow_factory=container.uow_factory, ids=container.ids, clock=container.clock
    )
    scope = ModelCallScope(
        tenant_id="default", purpose=ModelPurpose.TRANSLATION, prompt_ref="t", author="me"
    )
    record = ModelCallRecord(
        scope=scope,
        tier=Tier.UNDERSTANDING,
        model_id="m",
        usage=Usage(),
        latency_ms=1,
        stop_reason="STOP",
        request={},
        response={},
    )

    await recorder.record(record)

    assert scope.is_authoring
    assert isinstance(container.db, MemoryStore)
    assert not container.db.snapshot().get("engine.model_call")
    with pytest.raises(ValueError, match="an author"):
        ModelCallScope(tenant_id="default", purpose=ModelPurpose.TRANSLATION, prompt_ref="t")


# --- the route --------------------------------------------------------------------------------


def _without_key(api: BuilderApi) -> httpx.AsyncClient:
    services = replace(
        api.services,
        translation=TranslationService(
            client=lambda: pytest.fail("no model may be called"),
            model_configured=False,
            tenant_id="default",
        ),
    )
    app = create_api_app([create_builder_router(services)])
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
    )


async def test_without_a_model_key_translation_is_a_plain_refusal(api: BuilderApi) -> None:
    async with _without_key(api) as client:
        refused = await client.post(TRANSLATE, json={"texts": ["Hi"], "from": "en", "to": ["hi"]})
        bounded = await client.post(TRANSLATE, json={"texts": [], "from": "en", "to": ["hi"]})

    body = assert_problem(refused, 422, "REFUSED")
    assert "GOOGLE_API_KEY" in body["detail"]
    assert_problem(bounded, 422, "BAD_REQUEST")


async def test_translate_is_guarded_like_every_builder_change(api: BuilderApi) -> None:
    payload = {"texts": ["Hi"], "from": "en", "to": ["hi"]}
    async with _client(api, client=("10.0.0.7", 5000)) as remote:
        from_lan = await remote.post(TRANSLATE, json=payload, headers=CLIENT_HEADERS)
    async with _client(api, LocalOnlyPolicy.of()) as local:
        no_header = await local.post(TRANSLATE, json=payload)
        evil = await local.post(TRANSLATE, json=payload, headers={**CLIENT_HEADERS, "Origin": EVIL})
        form = await local.post(
            TRANSLATE,
            content="texts=Hi",
            headers={**CLIENT_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
        )
        forwarded = await local.post(
            TRANSLATE, json=payload, headers={**CLIENT_HEADERS, "X-Forwarded-For": "127.0.0.1"}
        )

    assert_problem(from_lan, 403, "NOT_LOCAL")
    assert_problem(no_header, 403, "CROSS_SITE")
    assert_problem(evil, 403, "CROSS_SITE")
    assert_problem(form, 415, "UNSUPPORTED_MEDIA_TYPE")
    assert_problem(forwarded, 403, "NOT_LOCAL")
