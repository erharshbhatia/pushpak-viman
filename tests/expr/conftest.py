import pytest

from engine.bootstrap import build_graph_validation_env
from engine.expr.port import ROOT_NAMES, CompiledExpr, ExprError, ExpressionEngine, ExprScope
from engine.graph.extensions import GraphExtensions

SCOPE = ExprScope(ROOT_NAMES | {"value", "item", "result"})


def acme_functions(extensions: GraphExtensions) -> None:
    extensions.functions.function("acme.is_code", arity=1)(
        lambda value: isinstance(value, str) and value.isdigit() and len(value) == 4
    )


@pytest.fixture
def engine() -> ExpressionEngine:
    return build_graph_validation_env(extension_hooks=[acme_functions]).expressions


def compile_ok(engine: ExpressionEngine, source: str | int | float | bool) -> CompiledExpr:
    compiled = engine.compile(source, SCOPE)
    assert not isinstance(compiled, ExprError), compiled
    return compiled
