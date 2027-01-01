"""The transcript of one scenario run: what the customer and the world did, what was said.

Printed on failure  so a broken scenario reads like the conversation it was.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from simulator.probe import Reply


class LineKind(StrEnum):
    USER = "user"
    REPLY = "reply"
    CONTACT = "contact"
    EVENT = "event"
    ADVANCE = "advance"
    FAULT = "fault"
    CRASH = "crash"
    EXPECT = "expect"
    ASSERT = "assert"
    NOTE = "note"
    VISITS = "visits"
    """The nodes the world visited in response to the entry (frame paths, in order)."""


_MARKS = {
    LineKind.USER: ">",
    LineKind.REPLY: "<",
    LineKind.EXPECT: "?",
    LineKind.ASSERT: "?",
}


@dataclass(frozen=True, slots=True)
class TranscriptLine:
    kind: LineKind
    text: str
    entry_index: int | None = None
    """Script entry that produced the line; `None` for the scenario start and `assert`."""
    nodes: tuple[str, ...] = ()
    """`VISITS` lines: the frame paths visited."""
    edges: tuple[str, ...] = ()

    def render(self) -> str:
        return f"{_MARKS.get(self.kind, '*')} {self.kind.value}: {self.text}"


@dataclass(slots=True)
class Transcript:
    """Append-only while the run is in progress; read by the report afterwards."""

    lines: list[TranscriptLine] = field(default_factory=list)

    def add(self, kind: LineKind, text: str, *, entry_index: int | None = None) -> None:
        self.lines.append(TranscriptLine(kind, text, entry_index))

    def add_visits(
        self, nodes: tuple[str, ...], *, entry_index: int | None, edges: tuple[str, ...] = ()
    ) -> None:
        if nodes or edges:
            self.lines.append(
                TranscriptLine(LineKind.VISITS, " → ".join(nodes), entry_index, nodes, edges)
            )

    def add_replies(self, replies: tuple[Reply, ...], *, entry_index: int | None) -> None:
        for reply in replies:
            text = reply.text
            if reply.buttons:
                text += "  [" + " | ".join(reply.buttons) + "]"
            self.add(LineKind.REPLY, text, entry_index=entry_index)

    def render(self, *, indent: str = "") -> str:
        return "\n".join(indent + line.render() for line in self.lines)
