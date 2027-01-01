"""`SandboxTemplateRenderer`: the production `TemplateRenderer` (graph-format §8).

Implements `engine.nodes.ports.TemplateRenderer` on Jinja2's `SandboxedEnvironment` with
`StrictUndefined`: a missing variable, or one whose fact is stale or `UNKNOWN`, is an error,
never a blank. Only the registered filters (`engine.response.filters`) and the kept built-ins
(`upper`, `lower`, `default`, `length`) exist; imports, macros, and includes are rejected at
validation (V011) and have no loader here. Language falls back to `en`, channel to `default`.

Values are records (JSON objects): on a record, `.name` and `['name']` read its field `name`
and nothing else, so a field called `update`, `items`, `values`, `keys` or `get` is the field,
not a dict method, and a missing field is undefined (an error), never a method's text.
Everything else still goes through the sandbox.
"""

from collections.abc import Mapping
from typing import Any, Literal

from jinja2 import StrictUndefined, Template, TemplateError, Undefined
from jinja2.sandbox import SandboxedEnvironment

from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import CompiledResponse
from engine.graph.spec.responses import LocalizedText, ResponseMode
from engine.nodes.ports import RenderError
from engine.response.filters import (
    JINJA_BUILTIN_FILTERS,
    FilterRegistry,
    default_filters,
)

DEFAULT_LANGUAGE = "en"
DEFAULT_CHANNEL = "default"

type Section = Literal["text", "fallback"]


class RecordSandbox(SandboxedEnvironment):
    """The sandbox, with field-only access on records (mappings): data never exposes a
    method, so a field name can never resolve to one."""

    def getattr(self, obj: Any, attribute: str) -> Any:
        if isinstance(obj, Mapping):
            return self._field(obj, attribute)
        return super().getattr(obj, attribute)

    def getitem(self, obj: Any, argument: Any) -> Any:
        if isinstance(obj, Mapping):
            return self._field(obj, argument)
        return super().getitem(obj, argument)

    def _field(self, record: Mapping[Any, Any], name: Any) -> Any | Undefined:
        try:
            return record[name]
        except (KeyError, TypeError):
            return self.undefined(obj=record, name=name)


class SandboxTemplateRenderer:
    """Renders response templates. Compiled templates are cached by source text (graph
    versions are immutable, so the set of sources is bounded by the loaded graphs)."""

    def __init__(self, filters: FilterRegistry | None = None) -> None:
        registry = filters if filters is not None else default_filters()
        environment = RecordSandbox(
            undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False
        )
        kept = {name: environment.filters[name] for name in JINJA_BUILTIN_FILTERS}
        environment.filters = {**kept, **registry}
        self._environment = environment
        self._cache: dict[str, Template] = {}

    def render(
        self,
        response: CompiledResponse,
        variables: Mapping[str, Value | Unknown],
        *,
        language: str,
        channel: str,
    ) -> str | RenderError:
        """A `TEMPLATE` response's text, or an `LLM_PHRASED` response's fallback."""
        section: Section = "text" if response.spec.mode is ResponseMode.TEMPLATE else "fallback"
        return self.render_section(response, section, variables, language=language, channel=channel)

    def render_section(
        self,
        response: CompiledResponse,
        section: Section,
        variables: Mapping[str, Value | Unknown],
        *,
        language: str,
        channel: str,
    ) -> str | RenderError:
        """Render one section (`text` or `fallback`) with the language/channel fallbacks."""
        texts = response.spec.text if section == "text" else response.spec.fallback
        source = select_template(texts, language=language, channel=channel)
        if source is None:
            return RenderError(
                f"response '{response.id}' has no {section} for {language}/{channel}"
            )
        return self.render_source(source, variables)

    def render_source(
        self, source: str, variables: Mapping[str, Value | Unknown]
    ) -> str | RenderError:
        """Render template text (e.g. an option label) with the same sandbox and filters."""
        try:
            template = self._compiled(source)
            return template.render(known_values(variables)).strip()
        except (TemplateError, TypeError, ValueError, RecursionError, SyntaxError) as error:
            # Authored templates meet runtime data here: a wrong-typed value (`length` of a
            # number, `inr` of text) is a render failure the caller handles, not a crash. A
            # template nested too deeply for Python to compile is one too.
            return RenderError(f"{type(error).__name__}: {error}")

    def _compiled(self, source: str) -> Template:
        template = self._cache.get(source)
        if template is None:
            template = self._environment.from_string(source)
            self._cache[source] = template
        return template


def select_template(texts: LocalizedText | None, *, language: str, channel: str) -> str | None:
    """Channel → `default`, then language → `en` (graph-format §8)."""
    for lang in dict.fromkeys((language, DEFAULT_LANGUAGE)):
        channels = (texts or {}).get(lang)
        if channels is None:
            continue
        for chan in dict.fromkeys((channel, DEFAULT_CHANNEL)):
            if chan in channels:
                return channels[chan]
    return None


def known_values(values: Mapping[str, Value | Unknown]) -> dict[str, object]:
    """Drop `UNKNOWN` values at any depth, so reading one fails as undefined."""
    return {key: _strip(value) for key, value in values.items() if not isinstance(value, Unknown)}


def _strip(value: Value | Unknown) -> object:
    if isinstance(value, dict):
        return known_values(value)
    if isinstance(value, list):
        return [_strip(item) for item in value if not isinstance(item, Unknown)]
    return value
