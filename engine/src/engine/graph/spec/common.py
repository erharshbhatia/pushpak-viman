"""Shared building blocks of the graph spec models (graph-format §2-§6)."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from engine.expr.functions import DURATION_LITERAL

IDENTIFIER = r"^[a-z][a-z0-9_]*$"
CTX_PATH = r"^ctx(\.[a-z_][a-zA-Z0-9_]*)+$"

type CelSource = str | bool | int | float
"""A CEL expression (YAML string) or a YAML literal (number, boolean) used as a constant."""

type Identifier = Annotated[str, StringConstraints(pattern=IDENTIFIER)]
type CtxPath = Annotated[str, StringConstraints(pattern=CTX_PATH)]
type DurationOrExpr = str | int
"""A duration literal (`15m`, `24h`, `3d`) or a CEL expression such as `params.wait`."""
type Duration = Annotated[str, StringConstraints(pattern=DURATION_LITERAL.pattern)]


class SpecModel(BaseModel):
    """Base for every spec model: immutable, unknown keys rejected (so typos fail V001)."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class FieldSpec(SpecModel):
    """A typed field: interface inputs/outputs, local type fields, policy and agent outputs."""

    type: str
    required: bool = True


def ctx_slot(path: str) -> str:
    """`ctx.account.id` → `account` (the top-level context slot a path writes or reads)."""
    return path.split(".")[1]


def is_duration_literal(value: object) -> bool:
    return isinstance(value, str) and bool(DURATION_LITERAL.match(value))


def duration_source(value: DurationOrExpr) -> CelSource:
    """A duration field as an expression: literals become `duration('15m')`, ints are seconds."""
    if isinstance(value, int):
        return f"duration('{value}s')"
    if is_duration_literal(value):
        return f"duration('{value}')"
    return value


GRAPH_REF = re.compile(r"^([a-z][a-z0-9_]*)@([1-9][0-9]*)$")

NonEmptyStr = Annotated[str, Field(min_length=1)]
