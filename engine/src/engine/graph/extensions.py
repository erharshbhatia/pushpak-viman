"""The registries connector packages extend at bootstrap: types, tools, expression functions,
and the vocabulary of start inputs and offers.

A connector package exposes a hook `(GraphExtensions) -> None` that registers its exported
types (`<connector>.Account`), its tool signatures, its expression functions
(`<connector>.is_customer_id`), and its vocabulary entries. Bootstrap calls every configured
hook once; the engine never names a connector.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from engine.expr.functions import FunctionRegistry, builtin_functions
from engine.graph.tools import InMemoryToolCatalog, builtin_tools
from engine.graph.types import InMemoryTypeRegistry
from engine.graph.vocabulary import InMemoryVocabulary


@dataclass(frozen=True, slots=True)
class GraphExtensions:
    types: InMemoryTypeRegistry = field(default_factory=InMemoryTypeRegistry)
    tools: InMemoryToolCatalog = field(default_factory=lambda: InMemoryToolCatalog(builtin_tools()))
    functions: FunctionRegistry = field(default_factory=builtin_functions)
    vocabulary: InMemoryVocabulary = field(default_factory=InMemoryVocabulary)


type GraphExtensionHook = Callable[[GraphExtensions], None]
