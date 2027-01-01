"""`ExpressionEngine` port: compile guards and mappings once, evaluate them many times.

Graph expressions are CEL (graph-format §5). The port speaks only vendor-neutral types: the
compiled form carries an `ExprAnalysis` (what the expression reads and calls) that the graph
linter uses for its dataflow rules, and evaluation takes an `Activation` of plain values.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from engine.domain.errors import EngineError
from engine.expr.unknown import UNKNOWN, Unknown, Value

type PathPart = str | int
type LiteralValue = bool | int | float

ROOT_NAMES = frozenset({"ctx", "input", "params", "turn", "conversation", "traversal", "now"})
"""Names every expression may read (graph-format §5.1); `value`, `result`, `item` are local."""

UNKNOWN_NAME = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ExprScope:
    """The names an expression may read where it appears (graph-format §5.1 plus node-local
    names)."""

    names: frozenset[str]

    def with_locals(self, *local_names: str) -> "ExprScope":
        return ExprScope(self.names | frozenset(local_names))


@dataclass(frozen=True, slots=True)
class Reference:
    """One read of a variable path, e.g. `ctx.account.id` → `("ctx", "account", "id")`.

    `guarded` is true when the read cannot fail because of absence: inside `has(...)` or
    `is_fresh(...)`, or in a branch that `has(<prefix>)` protects (`has(x) ? x.y : …`,
    `has(x) && x.y`). Definite-assignment analysis ignores guarded reads.
    """

    path: tuple[PathPart, ...]
    guarded: bool = False
    fresh_guarded: bool = False
    """Also known fresh (`is_fresh(...)` or a branch it protects). `has(...)` of a stale
    value is `false`, so only `is_fresh` protects a read against staleness (V010)."""
    column: int | None = None

    @property
    def root(self) -> str:
        return str(self.path[0])


class OperandKind(StrEnum):
    """What an operand is, as far as the parse tree shows without evaluating it."""

    PATH = "PATH"
    STRING = "STRING"
    NUMBER = "NUMBER"
    BOOL = "BOOL"
    NULL = "NULL"
    LIST = "LIST"
    MAP = "MAP"
    OTHER = "OTHER"
    """An operator or call result, a macro variable, anything else: its type is unknown."""


@dataclass(frozen=True, slots=True)
class Operand:
    """One operand of a comparison or call: a read path, a literal, or something else.

    `path` is set for `PATH` (a root the expression may read, never a macro variable); `text`
    is a string literal's value."""

    kind: OperandKind
    path: tuple[PathPart, ...] | None = None
    text: str | None = None
    items: tuple["Operand", ...] = ()
    """A `LIST` literal's elements, each as an operand."""


@dataclass(frozen=True, slots=True)
class Comparison:
    """`left <operator> right` for `==`, `!=`, `<`, `<=`, `>`, `>=` (type checks, V023)."""

    operator: str
    left: Operand
    right: Operand
    column: int | None = None


@dataclass(frozen=True, slots=True)
class CallFact:
    """A call of a global function (or the `size()` method) and its operands (V023)."""

    function: str
    args: tuple[Operand, ...]
    column: int | None = None


@dataclass(frozen=True, slots=True)
class ExprAnalysis:
    """What an expression reads and calls; vendor-neutral, computed at compile time."""

    references: tuple[Reference, ...] = ()
    functions: frozenset[str] = frozenset()
    compared_paths: frozenset[tuple[PathPart, ...]] = frozenset()
    """Paths used as an operand of `<`, `<=`, `>`, `>=` (a counter check, validation V015)."""
    may_be_unknown: bool = False
    """True if the expression mentions `UNKNOWN` or calls a function that can return it."""
    simple_path: tuple[PathPart, ...] | None = None
    """Set when the whole expression is a plain path (`ctx.a.b[0]`): evaluated without CEL."""
    whole: Operand | None = None
    """The whole expression as an operand (a path or a literal; `OTHER` otherwise)."""
    comparisons: tuple[Comparison, ...] = ()
    calls: tuple[CallFact, ...] = ()
    outcomes: tuple[Operand, ...] = ()
    """What the expression can yield: the leaves of its conditionals (`c ? a : b` yields
    `a` or `b`), each as an operand (a value read from the message vs. a code)."""
    literal_items: tuple[str, ...] | None = None
    """Every element the expression can yield when it builds a list only from string
    literals (lists joined with `+`, picked by conditionals, narrowed by `filter`); None
    when any part of the list comes from data (a menu whose options are listable)."""

    def reads_of(self, root: str) -> tuple[Reference, ...]:
        return tuple(ref for ref in self.references if ref.root == root)


@dataclass(frozen=True, slots=True)
class CompiledExpr:
    """A compiled expression. Adapters subclass it to attach their program."""

    source: str
    analysis: ExprAnalysis = field(default_factory=ExprAnalysis)
    literal: Value | None = None
    is_literal: bool = False


@dataclass(frozen=True, slots=True)
class ExprError:
    """Why an expression did not compile (syntax, unknown name, unknown function, arity)."""

    message: str
    column: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Activation:
    """The values an evaluation may read (graph-format §5.1).

    Callers pass stale or missing `ctx` slots as `UNKNOWN` (freshness is the caller's
    business: the walker knows each fact's age). `local` holds `value`, `result`, `item`.
    """

    ctx: Mapping[str, Value | Unknown] = field(default_factory=dict)
    params: Mapping[str, Value] = field(default_factory=dict)
    input: Mapping[str, Value | Unknown] = field(default_factory=dict)
    turn: Value | Unknown = UNKNOWN
    conversation: Value | Unknown = UNKNOWN
    traversal: Value | Unknown = UNKNOWN
    now: datetime | Unknown = UNKNOWN
    local: Mapping[str, Value | Unknown] = field(default_factory=dict)

    def variables(self) -> dict[str, Value | Unknown]:
        """Every root name with its value (locals last, so they cannot be shadowed)."""
        values: dict[str, Value | Unknown] = {
            "ctx": dict(self.ctx),
            "params": dict(self.params),
            "input": dict(self.input),
            "turn": self.turn,
            "conversation": self.conversation,
            "traversal": self.traversal,
            "now": self.now,
        }
        values.update(self.local)
        return values


class ExpressionEvaluationError(EngineError):
    """An expression failed for a reason other than `UNKNOWN` (e.g. a type mismatch).

    Validation (V005) catches most causes at publish time; what remains is data of an
    unexpected shape, which the caller treats as a node failure.
    """


class ExpressionEngine(Protocol):
    """Compiles and evaluates graph expressions.

    `compile` is pure and deterministic (safe to call at publish time and cache).
    `evaluate` is pure: no I/O, no clock (only `activation.now`), no randomness.
    """

    def compile(self, source: str | LiteralValue, scope: ExprScope) -> CompiledExpr | ExprError:
        """Parse `source` and check its names and functions against `scope`.

        YAML numbers and booleans are literals and always compile.
        """
        ...

    def evaluate(self, expr: CompiledExpr, activation: Activation) -> Value | Unknown:
        """Evaluate `expr`; missing fields and `UNKNOWN` inputs yield `UNKNOWN`.

        Raises `ExpressionEvaluationError` for any other failure.
        """
        ...
