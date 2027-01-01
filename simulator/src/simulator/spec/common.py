"""Shared building blocks of the `tests.yaml` models (graph-format §12)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

type NodeName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(/[a-z][a-z0-9_]*)*$")]
"""A node id (`create_order`) or a frame path (`identify_account/confirm_one`)."""

REFERENCE_PREFIX = "$"


class SpecModel(BaseModel):
    """Base for every `tests.yaml` model: immutable, unknown keys rejected (typos fail loudly)."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


def ctx_path(path: str) -> str:
    """`ctx.order.id`, `order.id` → `order.id` (context paths are written either way)."""
    return path.removeprefix("ctx.")


def is_reference(value: object) -> bool:
    return isinstance(value, str) and value.startswith(REFERENCE_PREFIX) and len(value) > 1


def reference_path(reference: str) -> str:
    """`$ctx.order.reference_id` / `$order.reference_id` → `order.reference_id`."""
    return ctx_path(reference.removeprefix(REFERENCE_PREFIX))
