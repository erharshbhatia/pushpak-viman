"""The hand-off teams (queues) a graph may send a case to: read from the teams file.

The list is configuration, not engine knowledge: each deployment names its own teams in
`config/teams.yaml` (`BuilderSettings.teams_file`). A missing file means no teams, and the
builder falls back to a free-text team name.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML

from engine.domain.errors import EngineError


class TeamConfigError(EngineError):
    """The teams file is malformed."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamInfo:
    name: str
    """The queue id a `HANDOFF` stores in `queue`."""
    title: str
    """The plain name the builder shows."""
    reasons: tuple[str, ...] = ()
    """Plain reasons commonly given when handing over to this team (suggestions only)."""


class _TeamSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str = Field(min_length=1)
    reasons: tuple[str, ...] = ()


def load_teams(path: Path) -> tuple[TeamInfo, ...]:
    """Read the teams file (a mapping of queue id to `title` and optional `reasons`), in file
    order; a missing file means no teams."""
    if not path.is_file():
        return ()
    document = YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(document, Mapping):
        raise TeamConfigError(f"{path}: expected a mapping of queue id → settings")
    teams: list[TeamInfo] = []
    for name, raw in document.items():
        try:
            spec = _TeamSpec.model_validate(raw)
        except ValidationError as error:
            raise TeamConfigError(f"{path}: team {name!r}: {error}") from error
        teams.append(TeamInfo(name=str(name), title=spec.title, reasons=spec.reasons))
    return tuple(teams)
