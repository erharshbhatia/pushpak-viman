"""SandboxTemplateRenderer and filters (graph-format §8)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.compiled import CompiledResponse
from engine.graph.jinja_syntax import JinjaTemplateSyntax
from engine.graph.spec.responses import ResponseSpec
from engine.graph.templates import DEFAULT_FILTERS, TemplateError
from engine.nodes.ports import RenderError, TemplateRenderer
from engine.response.filters import (
    FilterInputError,
    default_filters,
    format_date,
    format_datetime,
    format_inr,
    format_mask,
)
from engine.response.templates import SandboxTemplateRenderer, select_template

RENDERER = SandboxTemplateRenderer()

type Variables = dict[str, Value | Unknown]


def response(**spec: object) -> CompiledResponse:
    return CompiledResponse(id="r", spec=ResponseSpec.model_validate(spec), templates={})


def template(text: str, **channels: str) -> CompiledResponse:
    return response(mode="TEMPLATE", text={"en": {"default": text, **channels}})


def test_renderer_satisfies_the_node_port() -> None:
    renderer: TemplateRenderer = RENDERER
    assert renderer.render(template("hi"), {}, language="en", channel="cli") == "hi"


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (Decimal("123456"), "₹1,23,456.00"),
        (123456, "₹1,23,456.00"),
        (Decimal("0"), "₹0.00"),
        (Decimal("999.5"), "₹999.50"),
        (Decimal("1000"), "₹1,000.00"),
        (Decimal("100000"), "₹1,00,000.00"),
        (Decimal("12345678.905"), "₹1,23,45,678.91"),
        ("2500.4", "₹2,500.40"),
        (Decimal("-100000"), "-₹1,00,000.00"),
    ],
)
def test_inr_uses_indian_digit_grouping(amount: object, text: str) -> None:
    assert format_inr(amount) == text


@pytest.mark.parametrize("bad", ["abc", True, "NaN", None])
def test_inr_rejects_non_numbers(bad: object) -> None:
    with pytest.raises(FilterInputError):
        format_inr(bad)


def test_date_datetime_and_mask_filters() -> None:
    at = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
    assert format_date("2026-09-24") == "24 Sep 2026"
    assert format_date(at) == "27 Sep 2026"
    assert format_datetime(at) == "27 Sep 2026, 09:30"
    assert format_datetime("2026-09-27T18:05:00+00:00") == "27 Sep 2026, 18:05"
    assert format_mask("12345678") == "••••5678"
    assert format_mask("12345678", 2) == "••••78"
    with pytest.raises(FilterInputError):
        format_date("next week")


def test_filter_set_matches_what_validation_allows() -> None:
    assert default_filters().names() == DEFAULT_FILTERS


def test_all_allowed_filters_render_in_a_template() -> None:
    at = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
    spec = template(
        "{{ ctx.amount | inr }} {{ ctx.due | date }} {{ ctx.at | datetime }} {{ ctx.id | mask(4) }} "
        "{{ ctx.s | upper }} {{ ctx.s | lower }} {{ ctx.rows | length }} "
        "{{ ctx.missing | default('n/a') }}"
    )
    values: Variables = {
        "ctx": {
            "amount": Decimal("1234.5"),
            "due": "2026-10-05",
            "at": at,
            "id": "ABCD12345",
            "s": "Ok",
            "rows": [1, 2],
        }
    }
    assert RENDERER.render(spec, values, language="en", channel="default") == (
        "₹1,234.50 05 Oct 2026 27 Sep 2026, 09:30 ••••2345 OK ok 2 n/a"
    )


def test_other_jinja_builtins_are_not_available() -> None:
    result = RENDERER.render(
        template("{{ ctx.s | title }}"), {"ctx": {"s": "x"}}, language="en", channel="default"
    )
    assert isinstance(result, RenderError)


def test_a_missing_variable_is_an_error_never_a_blank() -> None:
    spec = template("Due {{ ctx.amount | inr }}")
    result = RENDERER.render(spec, {"ctx": {}}, language="en", channel="default")
    assert isinstance(result, RenderError)
    assert "amount" in result.message


def test_an_unknown_value_is_an_error() -> None:
    spec = template("Due {{ ctx.amount }}")
    result = RENDERER.render(spec, {"ctx": {"amount": UNKNOWN}}, language="en", channel="default")
    assert isinstance(result, RenderError)


@pytest.mark.parametrize(
    "source", ["{{ ctx.a | inr }}", "{{ ctx.n | length }}", "{{ ctx.a | date }}"]
)
def test_a_bad_filter_input_is_an_error(source: str) -> None:
    result = RENDERER.render(
        template(source), {"ctx": {"a": "lots", "n": 5}}, language="en", channel="default"
    )
    assert isinstance(result, RenderError)


def test_optional_values_are_tested_with_is_defined() -> None:
    spec = template("{% if ctx.receipt is defined %}R{% else %}none{% endif %}")
    assert RENDERER.render(spec, {"ctx": {}}, language="en", channel="default") == "none"


def test_channel_falls_back_to_default_and_language_to_english() -> None:
    spec = template("plain {{ ctx.n }}", whatsapp="*{{ ctx.n }}*")
    values: Variables = {"ctx": {"n": 1}}
    assert RENDERER.render(spec, values, language="en", channel="whatsapp") == "*1*"
    assert RENDERER.render(spec, values, language="en", channel="cli") == "plain 1"
    assert RENDERER.render(spec, values, language="bn", channel="whatsapp") == "*1*"
    assert RENDERER.render(spec, values, language="hi", channel="webchat") == "plain 1"


def test_a_localized_text_wins_over_english() -> None:
    texts = {"en": {"default": "hello"}, "hi": {"default": "namaste"}}
    assert select_template(texts, language="hi", channel="cli") == "namaste"
    assert select_template(texts, language="ta", channel="cli") == "hello"
    assert select_template({"hi": {"whatsapp": "x"}}, language="en", channel="cli") is None


def test_missing_text_for_every_fallback_is_an_error() -> None:
    spec = response(mode="TEMPLATE", text={"hi": {"whatsapp": "x"}})
    assert isinstance(RENDERER.render(spec, {}, language="en", channel="cli"), RenderError)


def test_llm_phrased_renders_its_fallback_and_sections_are_selectable() -> None:
    spec = response(
        mode="LLM_PHRASED",
        instructions="explain",
        evidence=["ctx.n"],
        fallback={"en": {"default": "Fallback {{ ctx.n }}"}},
    )
    values: Variables = {"ctx": {"n": 2}}
    assert RENDERER.render(spec, values, language="en", channel="default") == "Fallback 2"
    assert isinstance(
        RENDERER.render_section(spec, "text", values, language="en", channel="default"), RenderError
    )


def test_render_source_renders_option_labels_with_item() -> None:
    assert RENDERER.render_source(
        "{{ item.period }} · {{ item.net | inr }}", {"item": {"period": "Aug 2026", "net": 1500}}
    ) == ("Aug 2026 · ₹1,500.00")


def test_sandbox_blocks_unsafe_attribute_access() -> None:
    result = RENDERER.render_source("{{ ctx.__class__.__mro__ }}", {"ctx": {}})
    assert isinstance(result, RenderError)


@pytest.mark.parametrize(
    "source",
    ["{{" + "(" * 6000 + "1" + ")" * 6000 + "}}", "{% if a %}" * 900 + "{% endif %}" * 900],
)
def test_too_deeply_nested_templates_are_syntax_errors(source: str) -> None:
    assert JinjaTemplateSyntax().analyze(source) == TemplateError("template too deeply nested")


def test_a_template_too_deep_to_compile_is_a_render_error() -> None:
    rendered = RENDERER.render_source("{% if a %}" * 300 + "x" + "{% endif %}" * 300, {"a": True})

    assert isinstance(rendered, RenderError)
