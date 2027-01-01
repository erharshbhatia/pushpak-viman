"""Helpers over the `celpy` / lark parse tree (CEL adapter internals)."""

from collections.abc import Iterator

import lark

from engine.expr.port import PathPart

type Path = tuple[PathPart, ...]
type Tree = lark.Tree[lark.Token]

WRAPPERS = frozenset(
    {"expr", "conditionalor", "conditionaland", "relation", "addition", "multiplication",
     "unary", "member", "primary", "paren_expr"}
)  # fmt: skip


def unwrap(tree: Tree) -> Tree:
    while tree.data in WRAPPERS:
        subtrees = [c for c in tree.children if isinstance(c, lark.Tree)]
        if len(subtrees) != 1 or len(tree.children) != 1:
            break
        tree = subtrees[0]
    return tree


def call_args(call: Tree) -> list[Tree]:
    for child in call.children:
        if isinstance(child, lark.Tree) and child.data == "exprlist":
            return [c for c in child.children if isinstance(c, lark.Tree)]
    return []


def bare_ident(tree: Tree) -> str | None:
    node = unwrap(tree)
    if node.data == "ident":
        token = node.children[0]
        return str(token) if isinstance(token, lark.Token) else None
    return None


def literal_path(tree: Tree) -> Path | None:
    path, dynamic = path_with_rest(unwrap(tree))
    return path if path and not dynamic else None


def path_with_rest(tree: Tree) -> tuple[Path, list[Tree]]:
    """The longest literal path of a member chain, plus the subtrees it could not absorb.

    `ctx.a[i].b` → (`("ctx", "a")`, [i]); `first(x).b` → (`()`, [first(x)]).
    """
    node = unwrap(tree)
    if node.data == "ident":
        token = node.children[0]
        return ((str(token),) if isinstance(token, lark.Token) else ()), []
    if node.data == "member_dot":
        base, name = node.children
        assert isinstance(base, lark.Tree)
        path, rest = path_with_rest(base)
        return ((*path, str(name)) if path and not rest else path), rest
    if node.data == "member_index":
        base, index = node.children
        assert isinstance(base, lark.Tree)
        assert isinstance(index, lark.Tree)
        path, rest = path_with_rest(base)
        literal = literal_index(index)
        if not path or rest or literal is None:
            return path, [*rest, index]
        return (*path, literal), rest
    return (), [node]


def literal_index(tree: Tree) -> PathPart | None:
    node = unwrap(tree)
    if node.data != "literal":
        return None
    token = node.children[0]
    if not isinstance(token, lark.Token):
        return None
    if token.type == "INT_LIT":
        return int(str(token))
    if token.type == "STRING_LIT":
        return str(token)[1:-1]
    return None


type Guard = tuple[Path, bool]
"""A path known present, and whether it is also known fresh (`is_fresh`) or only present."""


def has_paths(condition: Tree, *, negate: bool) -> frozenset[Guard]:
    """Guards that hold when `condition` is true (or false, with `negate`).

    `has(p)` proves presence; `is_fresh(ctx.slot…)` proves presence and freshness.
    """
    node = unwrap(condition)
    kind = node.data
    subtrees = [c for c in node.children if isinstance(c, lark.Tree)]
    name = str(node.children[0]) if kind == "ident_arg" else ""
    if name in {"has", "is_fresh"} and not negate:
        args = call_args(node)
        path = literal_path(args[0]) if len(args) == 1 else None
        return frozenset({(path, name == "is_fresh")}) if path is not None else frozenset()
    if kind == "unary" and len(subtrees) == 2 and subtrees[0].data == "unary_not":
        return has_paths(subtrees[1], negate=not negate)
    joins = {"conditionaland": not negate, "conditionalor": negate}
    if kind in joins and len(subtrees) == 2 and joins[kind]:
        return has_paths(subtrees[0], negate=negate) | has_paths(subtrees[1], negate=negate)
    return frozenset()


def column_of(tree: Tree) -> int | None:
    for token in tokens(tree):
        return token.column
    return None


def tokens(tree: Tree) -> Iterator[lark.Token]:
    for value in tree.scan_values(lambda v: isinstance(v, lark.Token)):
        assert isinstance(value, lark.Token)
        yield value
