"""`TemplateSyntax` on Jinja2's sandbox parser (syntax, variables, filters; no rendering).

Jinja's parser and code generator recurse per nesting level, so a template nested deeply
enough (thousands of `(`, `[` or `{% if %}`) would blow the Python stack: that is reported as
a `TemplateError` ("too deeply nested"), like any other syntax problem.
"""

from jinja2 import TemplateSyntaxError, meta, nodes
from jinja2.sandbox import SandboxedEnvironment

from engine.graph.templates import TemplateAnalysis, TemplateError

_FORBIDDEN = (nodes.Import, nodes.FromImport, nodes.Include, nodes.Macro, nodes.Extends)


TOO_DEEP = "template too deeply nested"


class JinjaTemplateSyntax:
    def analyze(self, source: str) -> TemplateAnalysis | TemplateError:
        try:
            return self._analyze(source)
        except RecursionError:
            return TemplateError(TOO_DEEP)

    def _analyze(self, source: str) -> TemplateAnalysis | TemplateError:
        # A fresh environment per template: stand-in filters below must not leak between calls.
        environment = SandboxedEnvironment(autoescape=False)
        try:
            tree = environment.parse(source)
        except TemplateSyntaxError as error:
            return TemplateError(error.message or "template syntax error", error.lineno)
        forbidden = next(iter(tree.find_all(_FORBIDDEN)), None)
        if forbidden is not None:
            kind = type(forbidden).__name__.lower()
            return TemplateError(f"{kind} is not allowed in templates", forbidden.lineno)
        slots = {
            node.attr
            for node in tree.find_all(nodes.Getattr)
            if isinstance(node.node, nodes.Name) and node.node.name == "ctx"
        }
        slots |= {
            str(node.arg.value)
            for node in tree.find_all(nodes.Getitem)
            if isinstance(node.node, nodes.Name)
            and node.node.name == "ctx"
            and isinstance(node.arg, nodes.Const)
        }
        filters = frozenset(node.name for node in tree.find_all(nodes.Filter))
        # Variable analysis runs Jinja's code generator, which rejects unknown filters and
        # tests; allowed filter names are checked by V011, so stand-ins suffice here.
        for name in filters:
            environment.filters.setdefault(name, _stand_in)
        for test in tree.find_all(nodes.Test):
            environment.tests.setdefault(test.name, _stand_in)
        return TemplateAnalysis(
            root_names=frozenset(meta.find_undeclared_variables(tree)),
            ctx_slots=frozenset(slots),
            filters=filters,
            reads=frozenset(_read_paths(tree)),
        )


def _read_paths(tree: nodes.Template) -> set[tuple[str, ...]]:
    """`name.a.b` and `name['a']` chains, from every attribute or constant-key read."""
    paths: set[tuple[str, ...]] = set()
    for node in tree.find_all((nodes.Getattr, nodes.Getitem)):
        path = _chain(node)
        if path is not None:
            paths.add(path)
    return paths


def _chain(node: nodes.Node) -> tuple[str, ...] | None:
    parts: list[str] = []
    current = node
    while True:
        if isinstance(current, nodes.Getattr):
            parts.append(current.attr)
            current = current.node
        elif (
            isinstance(current, nodes.Getitem)
            and isinstance(current.arg, nodes.Const)
            and isinstance(current.arg.value, str)
        ):
            parts.append(current.arg.value)
            current = current.node
        elif isinstance(current, nodes.Name):
            return (current.name, *reversed(parts))
        else:
            return None


def _stand_in(value: object, *args: object) -> object:
    return value
