"""Every plan action kind has an older act name for `expect.binding.act` (graph-format §12).

The kinds are read from the `Action` union at runtime, so a new action kind without an entry
in `LEGACY_ACTS` fails here instead of surfacing as an undocumented upper-cased name.
"""

from typing import Annotated, get_args, get_origin

import pytest

from engine.conversation.plan import Action
from simulator.harness.probe import LEGACY_ACTS, legacy_act


def _action_kinds() -> set[str]:
    annotated = Action.__value__
    assert get_origin(annotated) is Annotated
    union = get_args(annotated)[0]
    members = get_args(union)
    return {member.model_fields["kind"].default for member in members}


def test_every_action_kind_has_a_legacy_act() -> None:
    kinds = _action_kinds()
    assert kinds, "the Action union has no members"
    assert kinds - LEGACY_ACTS.keys() == set()


def test_the_map_names_only_action_kinds() -> None:
    assert LEGACY_ACTS.keys() - _action_kinds() == set()


def test_close_and_post_to_team_have_their_own_names() -> None:
    def act(kind: str) -> str:
        return legacy_act({"version": 2, "plan": {"action": {"kind": kind}}})

    assert act("Close") == "CLOSE"
    assert act("PostToTeam") == "AGENT_TEAM"


@pytest.mark.parametrize("language", ["hi", None], ids=["supported", "unsupported"])
def test_language_requests_have_their_own_act(language: str | None) -> None:
    act = legacy_act(
        {"version": 2, "plan": {"action": {"kind": "LanguageChange", "language": language}}}
    )

    assert act == "LANGUAGE_CHANGE"
