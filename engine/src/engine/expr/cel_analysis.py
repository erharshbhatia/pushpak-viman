"""Static analysis of a parsed CEL expression (CEL adapter internals).

Walks the `celpy` parse tree once and produces the vendor-neutral `ExprAnalysis` (reads,
functions, compared paths), the name/function errors, and the source rewrites the adapter
applies before building the program:

- `ns.fn(args)` for a registered function namespace becomes `ns__fn(args)` (CEL has no
  namespaced functions; `ns` is not a variable);
- `is_fresh(ctx.slot…)` becomes `is_fresh('slot', _fresh_slots)`, since a stale value reaches
  CEL as an error and a normal function would never see it.
"""

from dataclasses import dataclass, field

import lark

from engine.expr.cel_tree import (
    Guard,
    Path,
    Tree,
    bare_ident,
    call_args,
    column_of,
    has_paths,
    literal_path,
    path_with_rest,
    unwrap,
)
from engine.expr.functions import IS_FRESH, FunctionRegistry
from engine.expr.port import (
    UNKNOWN_NAME,
    CallFact,
    Comparison,
    ExprAnalysis,
    ExprError,
    Operand,
    OperandKind,
    Reference,
)

FRESH_SLOTS_NAME = "_fresh_slots"
MACROS = frozenset({"exists", "all", "exists_one", "map", "filter"})
STANDARD_FUNCTIONS = frozenset(
    {
        "size",
        "int",
        "uint",
        "double",
        "string",
        "bytes",
        "bool",
        "duration",
        "timestamp",
        "type",
        "matches",
        "contains",
        "startsWith",
        "endsWith",
        "getDate",
        "getDayOfMonth",
        "getDayOfWeek",
        "getDayOfYear",
        "getFullYear",
        "getMonth",
        "getHours",
        "getMilliseconds",
        "getMinutes",
        "getSeconds",
    }
)
_COMPARISONS = frozenset({"relation_lt", "relation_le", "relation_gt", "relation_ge"})
_OPERATORS = {
    "relation_eq": "==",
    "relation_ne": "!=",
    "relation_lt": "<",
    "relation_le": "<=",
    "relation_gt": ">",
    "relation_ge": ">=",
}
_LITERAL_KINDS = {
    "INT_LIT": OperandKind.NUMBER,
    "UINT_LIT": OperandKind.NUMBER,
    "FLOAT_LIT": OperandKind.NUMBER,
    "BOOL_LIT": OperandKind.BOOL,
    "NULL_LIT": OperandKind.NULL,
}
_STRING_LITERALS = frozenset({"STRING_LIT", "MLSTRING_LIT"})
_TRIPLE_QUOTES = frozenset({3 * "'", 3 * '"'})
_OTHER = Operand(OperandKind.OTHER)


@dataclass(frozen=True, slots=True)
class Rewrite:
    start: int
    end: int
    text: str


@dataclass(slots=True)
class AnalysisResult:
    analysis: ExprAnalysis
    rewrites: list[Rewrite]
    errors: list[ExprError]


@dataclass(slots=True)
class _Walker:
    scope: frozenset[str]
    functions: FunctionRegistry
    references: list[Reference] = field(default_factory=list)
    called: set[str] = field(default_factory=set)
    compared: set[Path] = field(default_factory=set)
    rewrites: list[Rewrite] = field(default_factory=list)
    errors: list[ExprError] = field(default_factory=list)
    comparisons: list[Comparison] = field(default_factory=list)
    calls: list[CallFact] = field(default_factory=list)
    mentions_unknown: bool = False

    def visit(self, tree: Tree, guards: frozenset[Guard], bound: frozenset[str]) -> None:
        kind = tree.data
        children = [c for c in tree.children if isinstance(c, lark.Tree)]
        if kind == "expr" and len(children) == 3:
            condition, then_branch, else_branch = children
            self.visit(condition, guards, bound)
            self.visit(then_branch, guards | has_paths(condition, negate=False), bound)
            self.visit(else_branch, guards | has_paths(condition, negate=True), bound)
        elif kind == "conditionaland" and len(children) == 2:
            self.visit(children[0], guards, bound)
            self.visit(children[1], guards | has_paths(children[0], negate=False), bound)
        elif kind == "conditionalor" and len(children) == 2:
            self.visit(children[0], guards, bound)
            self.visit(children[1], guards | has_paths(children[0], negate=True), bound)
        elif kind == "relation" and len(children) == 2 and children[0].data in _OPERATORS:
            left = children[0].children[0]
            if isinstance(left, lark.Tree):
                self.comparisons.append(
                    Comparison(
                        _OPERATORS[children[0].data],
                        self.operand(left, bound),
                        self.operand(children[1], bound),
                        column_of(tree),
                    )
                )
            if children[0].data in _COMPARISONS:
                for operand in (left, children[1]):
                    path = literal_path(operand) if isinstance(operand, lark.Tree) else None
                    if path is not None:
                        self.compared.add(path)
            self.visit_children(children, guards, bound)
        elif kind == "ident_arg":
            self.visit_call(tree, guards, bound)
        elif kind == "member_dot_arg":
            self.visit_method(tree, guards, bound)
        elif kind in {"member_dot", "member_index", "ident"}:
            self.visit_path(tree, guards, bound)
        elif kind in {"dot_ident", "dot_ident_arg", "member_object"}:
            self.errors.append(
                ExprError("message types and leading-dot names are not supported", column_of(tree))
            )
        else:
            self.visit_children(children, guards, bound)

    def visit_children(
        self, children: list[Tree], guards: frozenset[Guard], bound: frozenset[str]
    ) -> None:
        for child in children:
            self.visit(child, guards, bound)

    def visit_path(self, tree: Tree, guards: frozenset[Guard], bound: frozenset[str]) -> None:
        path, rest = path_with_rest(tree)
        for subtree in rest:
            self.visit(subtree, guards, bound)
        if not path:
            return
        root = str(path[0])
        if root in bound:
            return
        if root == UNKNOWN_NAME and len(path) == 1:
            self.mentions_unknown = True
            return
        if root not in self.scope:
            self.errors.append(ExprError(f"unknown name '{root}'", column_of(tree)))
            return
        matching = [fresh for g, fresh in guards if path[: len(g)] == g]
        self.references.append(
            Reference(
                path=path,
                guarded=bool(matching),
                fresh_guarded=any(matching),
                column=column_of(tree),
            )
        )

    def visit_call(self, tree: Tree, guards: frozenset[Guard], bound: frozenset[str]) -> None:
        name_token = tree.children[0]
        assert isinstance(name_token, lark.Token)
        name = str(name_token)
        args = call_args(tree)
        if name == "has" and len(args) == 1 and literal_path(args[0]) is not None:
            self.guarded_read(args[0], bound, fresh=False)
            return
        if name == IS_FRESH:
            self.visit_is_fresh(tree, args, bound)
            return
        self.check_function(name, len(args), name_token)
        self.calls.append(
            CallFact(name, tuple(self.operand(a, bound) for a in args), name_token.column)
        )
        self.visit_children(args, guards, bound)

    def visit_is_fresh(self, tree: Tree, args: list[Tree], bound: frozenset[str]) -> None:
        path = literal_path(args[0]) if len(args) == 1 else None
        if path is None or len(path) < 2 or path[0] != "ctx":
            self.errors.append(ExprError("is_fresh() expects a ctx path", column_of(tree)))
            return
        self.guarded_read(args[0], bound, fresh=True)
        exprlist = next(c for c in tree.children if isinstance(c, lark.Tree))
        self.called.add(IS_FRESH)
        self.rewrites.append(
            Rewrite(
                exprlist.meta.start_pos, exprlist.meta.end_pos, f"'{path[1]}', {FRESH_SLOTS_NAME}"
            )
        )

    def guarded_read(self, arg: Tree, bound: frozenset[str], *, fresh: bool) -> None:
        path = literal_path(arg)
        if path is None:
            return
        root = str(path[0])
        if root in bound:
            return
        if root not in self.scope:
            self.errors.append(ExprError(f"unknown name '{root}'", column_of(arg)))
            return
        self.references.append(
            Reference(path=path, guarded=True, fresh_guarded=fresh, column=column_of(arg))
        )

    def visit_method(self, tree: Tree, guards: frozenset[Guard], bound: frozenset[str]) -> None:
        receiver, method_token = tree.children[0], tree.children[1]
        assert isinstance(receiver, lark.Tree)
        assert isinstance(method_token, lark.Token)
        method, args = str(method_token), call_args(tree)
        namespace = bare_ident(receiver)
        if namespace is not None and namespace not in self.scope | bound:
            qualified = f"{namespace}.{method}"
            if namespace in self.functions.namespaces():
                self.check_function(qualified, len(args), method_token)
                self.rewrites.append(
                    Rewrite(
                        receiver.meta.start_pos, method_token.end_pos or 0, f"{namespace}__{method}"
                    )
                )
                self.visit_children(args, guards, bound)
                return
        if method in MACROS and len(args) != 2:
            # cel-python 0.5 has no three-argument map(x, filter, value).
            self.errors.append(
                ExprError(
                    f"{method}() takes (variable, expression); use filter() then map()",
                    method_token.column,
                )
            )
            return
        if method in MACROS and bare_ident(args[0]) is not None:
            self.called.add(method)
            self.visit(receiver, guards, bound)
            self.visit(args[1], guards, bound | {str(bare_ident(args[0]))})
            return
        if method not in STANDARD_FUNCTIONS and method not in MACROS:
            self.errors.append(ExprError(f"unknown function '{method}'", method_token.column))
        if method == "size" and not args:
            self.calls.append(
                CallFact(method, (self.operand(receiver, bound),), method_token.column)
            )
        self.called.add(method)
        self.visit(receiver, guards, bound)
        self.visit_children(args, guards, bound)

    def check_function(self, name: str, arity: int, token: lark.Token) -> None:
        self.called.add(name)
        registered = self.functions.get(name)
        if registered is not None:
            if registered.arity != arity:
                self.errors.append(
                    ExprError(
                        f"{name}() takes {registered.arity} argument(s), got {arity}", token.column
                    )
                )
            return
        if name not in STANDARD_FUNCTIONS:
            self.errors.append(ExprError(f"unknown function '{name}'", token.column))

    def operand(self, tree: Tree, bound: frozenset[str]) -> Operand:
        """`tree` as an operand: a read path of a root in scope, a literal, or `OTHER`."""
        node = unwrap(tree)
        if node.data == "literal":
            return _literal(node)
        if node.data == "list_lit":
            items = next((c for c in node.children if isinstance(c, lark.Tree)), None)
            elements = [c for c in items.children if isinstance(c, lark.Tree)] if items else []
            return Operand(OperandKind.LIST, items=tuple(self.operand(e, bound) for e in elements))
        if node.data == "map_lit":
            return Operand(OperandKind.MAP)
        path = literal_path(node)
        if path and str(path[0]) in self.scope and str(path[0]) not in bound:
            return Operand(OperandKind.PATH, path=path)
        return _OTHER

    def outcomes(self, tree: Tree) -> tuple[Operand, ...]:
        """The operands `tree` can yield: both branches of each conditional, else itself."""
        node = unwrap(tree)
        branches = [c for c in node.children if isinstance(c, lark.Tree)]
        if node.data == "expr" and len(branches) == 3:
            return self.outcomes(branches[1]) + self.outcomes(branches[2])
        return (self.operand(node, frozenset()),)

    def may_be_unknown(self) -> bool:
        if self.mentions_unknown:
            return True
        for name in self.called:
            registered = self.functions.get(name)
            if registered is not None and registered.may_return_unknown:
                return True
        return False


def _literal(node: Tree) -> Operand:
    token = node.children[0]
    if not isinstance(token, lark.Token):
        return _OTHER
    if token.type in _STRING_LITERALS:
        return Operand(OperandKind.STRING, text=string_value(str(token)))
    return Operand(_LITERAL_KINDS.get(token.type, OperandKind.OTHER))


def string_value(literal: str) -> str | None:
    """The value of a CEL string literal (`'PAID'`, `"PAID"`, `r'x'`, triple-quoted), or
    None when it holds an escape sequence: the value is only compared with declared enum
    values, whose characters are letters, digits and `_`."""
    raw = literal[:1] in {"r", "R"}
    body = literal[1:] if raw else literal
    quote = body[:3] if body[:3] in _TRIPLE_QUOTES else body[:1]
    text = body[len(quote) : len(body) - len(quote)]
    return text if raw or "\\" not in text else None


def analyze(tree: Tree, scope: frozenset[str], functions: FunctionRegistry) -> AnalysisResult:
    walker = _Walker(scope=scope, functions=functions)
    walker.visit(tree, frozenset(), frozenset())
    top_path = literal_path(tree)
    analysis = ExprAnalysis(
        references=tuple(walker.references),
        functions=frozenset(walker.called),
        compared_paths=frozenset(walker.compared),
        may_be_unknown=walker.may_be_unknown(),
        simple_path=top_path if top_path and str(top_path[0]) in scope else None,
        whole=walker.operand(tree, frozenset()),
        comparisons=tuple(walker.comparisons),
        calls=tuple(walker.calls),
        outcomes=walker.outcomes(tree),
        literal_items=literal_items(tree),
    )
    return AnalysisResult(analysis=analysis, rewrites=walker.rewrites, errors=walker.errors)


def literal_items(tree: Tree) -> tuple[str, ...] | None:
    """The strings a list expression built only from string literals can hold (see
    `ExprAnalysis.literal_items`), in first-seen order; None for anything else."""
    node = unwrap(tree)
    subtrees = [c for c in node.children if isinstance(c, lark.Tree)]
    parts: list[Tree]
    if node.data == "expr" and len(subtrees) == 3:
        parts = subtrees[1:]
    elif node.data == "addition" and len(subtrees) == 2 and subtrees[0].data == "addition_add":
        left = [c for c in subtrees[0].children if isinstance(c, lark.Tree)]
        if len(left) != 1:
            return None
        parts = [left[0], subtrees[1]]
    elif node.data == "member_dot_arg" and str(node.children[1]) == "filter":
        parts = [subtrees[0]]
    elif node.data == "list_lit":
        elements = [c for c in subtrees[0].children if isinstance(c, lark.Tree)] if subtrees else []
        texts = [_literal(unwrap(e)) if unwrap(e).data == "literal" else _OTHER for e in elements]
        if any(t.kind is not OperandKind.STRING or t.text is None for t in texts):
            return None
        return tuple(dict.fromkeys(str(t.text) for t in texts))
    else:
        return None
    found: list[str] = []
    for part in parts:
        items = literal_items(part)
        if items is None:
            return None
        found.extend(items)
    return tuple(dict.fromkeys(found))


def tree_depth(tree: Tree) -> int:
    """The nesting depth of a parse tree, measured without recursion (deep trees are what
    this guards against: the analysis and CEL's evaluator both recurse per level)."""
    deepest = 0
    pending: list[tuple[Tree | lark.Token, int]] = [(tree, 1)]
    while pending:
        node, depth = pending.pop()
        deepest = max(deepest, depth)
        if isinstance(node, lark.Tree):
            pending.extend((child, depth + 1) for child in node.children)
    return deepest


def apply_rewrites(text: str, rewrites: list[Rewrite]) -> str:
    for rewrite in sorted(rewrites, key=lambda r: r.start, reverse=True):
        text = text[: rewrite.start] + rewrite.text + text[rewrite.end :]
    return text
