"""`when_known` on a question node: skip or confirm with a value carried in at start
(graph-format §6.4).

`COLLECT` and `CHOOSE` may declare it. On the node's first visit in its frame, a fresh carried
value at `from` (default the node's `save_as`) that passes the node's own checks is used
once: `skip` saves it without asking, `confirm` asks a keep-or-change question first.
"""

from collections.abc import Iterable
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from engine.graph.spec.common import CtxPath, SpecModel
from engine.graph.spec.nodes.base import RefSite

INPUT_PATH = r"^input(\.[a-z_][a-zA-Z0-9_]*)+$"
type InputPath = Annotated[str, StringConstraints(pattern=INPUT_PATH)]

SKIP_MODE = "skip"
CONFIRM_MODE = "confirm"


class WhenKnownSpec(SpecModel):
    mode: Literal["skip", "confirm"]
    from_: CtxPath | InputPath | None = Field(
        default=None, alias="from", exclude_if=lambda value: value is None
    )
    """Where the carried value is read (a plain `ctx.<slot>` or `input.<name>`); default the
    node's `save_as`. A subgraph reads what its caller passed through its interface."""
    confirm_prompt: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Response id of the keep-or-change question; required with `mode: confirm` (V040)."""

    def source_path(self, save_as: str) -> str:
        return self.from_ if self.from_ is not None else save_as


def when_known_refs(when_known: "WhenKnownSpec | None") -> Iterable[RefSite]:
    """The confirm question's response, for V011 and V031."""
    if when_known is not None and when_known.confirm_prompt is not None:
        yield RefSite(("when_known", "confirm_prompt"), when_known.confirm_prompt)
