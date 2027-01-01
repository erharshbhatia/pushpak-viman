"""What `FETCH` and `ACT` share: tool inputs from compiled expressions and the visit deadline.

Inputs are the evaluated expressions (`Value`s: strings, numbers, `Decimal`, aware
`datetime`, `timedelta`, lists, maps). An input that evaluates to `UNKNOWN` is left out, so
an optional request field keeps its default and a required one fails validation in the
gateway (`INVALID_INPUT`) instead of sending a guess. The gateway validates
the rest against the operation's request model in lax mode: ISO strings and midnight
timestamps become dates, numbers become decimals, strings become enum members.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import site_key
from engine.graph.positions import YamlPath
from engine.nodes.context import NodeContext
from engine.nodes.values import as_duration


def tool_inputs(ctx: NodeContext, prefix: YamlPath, fields: Iterable[str]) -> dict[str, object]:
    request: dict[str, object] = {}
    for field in fields:
        value: Value | Unknown = ctx.evaluate(site_key((*prefix, field)))
        if not isinstance(value, Unknown):
            request[field] = value
    return request


def visit_deadline(ctx: NodeContext, *extra: timedelta | None) -> datetime | None:
    """The earliest of the node's `timeout` (a common field) and `extra` limits, from now."""
    limits = [limit for limit in extra if limit is not None]
    if ctx.node.spec.timeout is not None:
        timeout = as_duration(ctx.evaluate("timeout"))
        if timeout is not None:
            limits.append(timeout)
    return ctx.now + min(limits) if limits else None
