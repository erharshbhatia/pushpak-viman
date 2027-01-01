"""A customer turn as the graph runtime sees it (graph-format §5.1 `turn`).

The conversation layer owns turns; the runtime needs only the id (for idempotent
`deliver_turn`), the text, a button payload, and attachment metadata (never content).
"""

from dataclasses import dataclass, field
from typing import NewType
from uuid import UUID

from engine.expr.unknown import Value

TurnId = NewType("TurnId", UUID)


@dataclass(frozen=True, slots=True, kw_only=True)
class Attachment:
    media_type: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Turn:
    id: TurnId
    text: str | None = None
    button: str | None = None
    """A button or list payload the channel returned (an option id, `yes`, `no`)."""
    attachments: tuple[Attachment, ...] = field(default_factory=tuple)

    def as_value(self) -> Value:
        """The `turn` variable of expressions and templates."""
        return {
            "id": str(self.id),
            "text": self.text,
            "button": self.button,
            "attachments": [
                {"media_type": a.media_type, "sha256": a.sha256, "size_bytes": a.size_bytes}
                for a in self.attachments
            ],
        }
