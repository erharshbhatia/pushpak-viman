"""Records in templates: a field name wins over a dict method.

`{{ ctx.update }}` once rendered "<built-in method update of dict object>", because Jinja
looks an attribute up before an item. On a record the renderer reads fields only."""

import pytest

from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.jinja_syntax import JinjaTemplateSyntax
from engine.graph.templates import TemplateError
from engine.nodes.ports import RenderError
from engine.response.templates import SandboxTemplateRenderer

RENDERER = SandboxTemplateRenderer()
COLLIDING = ("update", "items", "values", "keys", "get", "pop", "copy")

type Variables = dict[str, Value | Unknown]


@pytest.mark.parametrize("name", COLLIDING)
def test_a_field_named_like_a_dict_method_is_the_field(name: str) -> None:
    variables: Variables = {"ctx": {name: {"status": "OPEN"}}}

    assert RENDERER.render_source(f"{{{{ ctx.{name}.status }}}}", variables) == "OPEN"
    assert RENDERER.render_source(f"{{{{ ctx['{name}'].status }}}}", variables) == "OPEN"
    assert RENDERER.render_source(f"{{{{ ctx.{name} }}}}", variables) == "{'status': 'OPEN'}"


@pytest.mark.parametrize("name", COLLIDING)
def test_a_missing_or_unknown_field_is_an_error_never_a_method(name: str) -> None:
    missing = RENDERER.render_source(f"Update: {{{{ ctx.{name} }}}}", {"ctx": {}})
    unknown = RENDERER.render_source(f"{{{{ ctx.{name} }}}}", {"ctx": {name: UNKNOWN}})

    for rendered in (missing, unknown):
        assert isinstance(rendered, RenderError)
        assert f"has no attribute '{name}'" in rendered.message
        assert "method" not in rendered.message


def test_record_methods_cannot_be_called() -> None:
    assert isinstance(RENDERER.render_source("{{ ctx.items() }}", {"ctx": {"a": 1}}), RenderError)


def test_the_sandbox_still_guards_everything_else() -> None:
    variables: Variables = {"ctx": {"name": "Asha", "orders": [{"amount": 5}]}}

    unsafe = RENDERER.render_source("{{ ctx.name.__class__.__mro__ }}", variables)
    record_dunder = RENDERER.render_source("{{ ctx.__class__ }}", variables)
    assert isinstance(unsafe, RenderError)
    assert "unsafe" in unsafe.message
    assert isinstance(record_dunder, RenderError)
    assert RENDERER.render_source("{{ ctx.name.upper() }}", variables) == "ASHA"
    assert RENDERER.render_source("{{ ctx.orders[0].amount }}", variables) == "5"
    assert RENDERER.render_source("{{ ctx.orders | length }}", variables) == "1"


def test_template_analysis_lists_the_field_paths_read() -> None:
    analysis = JinjaTemplateSyntax().analyze(
        "{{ ctx.update.status }} {{ ctx['ticket'].ticket_no }} {{ params.x }}"
        "{% for o in ctx.orders %}{{ o.amount }}{% endfor %}{{ ctx.a[ctx.i].b }}"
    )

    assert not isinstance(analysis, TemplateError)
    assert {
        ("ctx", "update", "status"),
        ("ctx", "ticket", "ticket_no"),
        ("params", "x"),
        ("ctx", "orders"),
        ("ctx", "a"),
        ("ctx", "i"),
    } <= analysis.reads
    assert not any(path[:2] == ("ctx", "a") and len(path) > 2 for path in analysis.reads)
