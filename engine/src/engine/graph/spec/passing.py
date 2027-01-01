"""`accepts` and `offers`: the start inputs a root graph takes and the values it makes
available once it has ended (graph-format §2.7).

Both name entries of the shared vocabulary (`engine.graph.vocabulary`); V039 checks the names,
the slots and their types. A graph that declares neither behaves, and is stored, exactly as
before the sections existed.
"""

from pydantic import Field

from engine.graph.spec.common import CtxPath, SpecModel, ctx_slot


class AcceptSpec(SpecModel):
    """One accepted start input: the `ctx` slot it lands in (default `ctx.<name>`)."""

    into: CtxPath | None = Field(default=None, exclude_if=lambda value: value is None)

    def slot(self, name: str) -> str:
        return ctx_slot(self.into) if self.into is not None else name


class OfferSpec(SpecModel):
    """One offered value: a plain `ctx.<slot>` path read from the ended run's root frame."""

    value: CtxPath
