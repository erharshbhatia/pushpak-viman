"""`graph`, `intents`, `interface`, `requires`, `defaults` sections (graph-format §2.1-§2.6)."""

from enum import StrEnum
from typing import Literal

from pydantic import Field

from engine.graph.spec.common import Duration, FieldSpec, Identifier, SpecModel


class GraphKind(StrEnum):
    ROOT = "ROOT"
    SUBGRAPH = "SUBGRAPH"


class GraphManifest(SpecModel):
    id: Identifier
    version: int = Field(ge=1)
    kind: GraphKind
    title: str
    description: str | None = None
    owner: str | None = None
    connectors: list[Identifier] = Field(default_factory=list)


class IntentSpec(SpecModel):
    id: str
    description: str
    examples: dict[str, list[str]] = Field(default_factory=dict)
    buttons: list[str] = Field(default_factory=list)
    menu_label: dict[str, str] = Field(default_factory=dict, exclude_if=lambda labels: not labels)
    """The text of this intent's menu choice, by language code. Display only: the
    menu, clarifications and "you also asked" show it, else the `en` label, else the graph's
    `title`. Left out of the dump when empty, so a graph without labels is stored, and
    checksummed, exactly as before the field existed."""
    about: str | None = Field(default=None, exclude_if=lambda about: about is None)
    """A short customer phrase for the request, said inside the conversation's
    plain fallback lines about it when no model words them. Authored customer wording, never
    an id (V043). Left out of the dump when absent, so stored graphs keep their checksums."""


class InterfaceSpec(SpecModel):
    inputs: dict[str, FieldSpec] = Field(default_factory=dict)
    outputs: dict[str, FieldSpec] = Field(default_factory=dict)
    outcomes: list[str] = Field(default_factory=list)


class RequiresSpec(SpecModel):
    assurance: Literal["L0", "L1", "L2"] | None = None
    channels: list[str] = Field(default_factory=list)


class DefaultsSpec(SpecModel):
    prompt_ttl: Duration | None = None
    on_prompt_expired: str | None = None
    allow_prefetch_data: bool = Field(default=True, exclude_if=bool)
    on_human_request: str | None = Field(default=None, exclude_if=lambda target: target is None)
    """ROOT only (V038): the node a customer's request for a person continues
    at, leaving the pending question as `on_prompt_expired` does. Absent = such requests are
    declined. Left out of the dump when absent, so stored graphs keep their checksums."""
