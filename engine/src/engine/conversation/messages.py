"""Conversation-level message texts, from config (`config/conversation/messages.<lang>.yaml`).

They are configuration, not code, so wording can change without an engine release, and
they never state an outcome.
"""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml import YAML


class NoticeDefinition(BaseModel):
    """Config for a signed notice sent to an existing conversation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    secret_env: str
    id_field: str
    text: str
    text_with_amount: str


class ConversationMessages(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    language: str
    greeting: str
    greeting_back: str
    greeting_named: str = "Dear {name}, welcome!"
    greeting_business: str = "Welcome! How can we help your team?"
    notices: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")], NoticeDefinition] = Field(
        default_factory=dict
    )
    menu: str
    menu_empty: str
    menu_unclear: str
    menu_unclear_again: str
    menu_again: str
    menu_more: str
    menu_greeting: str
    menu_instead: str
    menu_person: str
    closing: str
    help: str
    clarify: str
    starting: str
    back_to: str
    waiting_status: str
    cancelled: str
    placed_confirm: str
    cannot_cancel: str
    stale_button: str
    agent_owned: str
    with_team: str
    with_team_person: str
    with_team_stop: str
    person_unavailable: str
    cannot_help: str
    not_understood: str
    emergency_label: str
    repeat_open: str
    next_paused: str
    next_queued: str
    noted: str
    already_noted: str
    still_needed: str
    answer_needed: str
    yes_label: str
    no_label: str
    failed: str
    idle_ended: str
    apology: str
    confirm_by_button: str
    language_changed: str = "From now on I'll reply in {language}."
    language_unsupported: str = "I can help in Bengali, Hindi or English. Please choose a language."
    given_confirm: str = "Earlier you told me {label}. Is it all right to use it here?"
    """Keep-or-change for a value the customer gave earlier in the conversation;
    `{label}` is the value, masked when personal, or the option chosen."""
    changed: str = "All right, we'll use that one."
    noted_about: str
    already_noted_about: str
    next_paused_about: str
    next_queued_about: str
    hand_over: str
    hand_over_about: str
    starting_also: str
    starting_also_about: str
    more_later: str
    """The `*_about` lines name one request by its intent's `about`
    phrase (`{about}`); `hand_over` brings the background request forward;
    `starting_also` keeps the message's other requests for after; `more_later` follows
    a start when the message asked for more than is kept."""


def load_messages(directory: Path, language: str = "en") -> ConversationMessages:
    """Parse `messages.<language>.yaml`; raises on a malformed file (startup fault)."""
    path = directory / f"messages.{language}.yaml"
    return ConversationMessages.model_validate(
        YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    )
