"""What the rules decide for one turn: one primary action plus records.

A `Plan` is plain, serialisable data (ids, never views): it is stored in `turn.understanding`
before dispatch, so a redelivered turn runs the stored plan instead of reading again. Every
plan names the rule that decided it (the rule id constants below). Records
are side effects that never run anything (`Objectives.record` / `amend`, agenda changes);
dispatch executes them before the action.
"""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.domain.language import ReplyLanguage

FORM_ONLY_RULE = "answer.form_only"
"""A typed yes to a gated write under `form_only`: asked again, to be tapped."""
TO_VERIFY_RULE = "answer.to_verify"
NOT_CHOSEN_RULE = "answer.not_chosen"
"""The choice check found the message does not choose the option."""
"""A typed yes to a gated write under `verified`: never dispatched as is; the caller checks it
and records `answer.verified` (delivered) or `answer.unverified` (asked again, to be tapped)."""
VERIFIED_RULE = "answer.verified"
UNVERIFIED_RULE = "answer.unverified"
JUMP_RULE = "placement.jump"
"""The message picks another option of a menu the active run asked before; the
run moves back to that menu (`Jump`)."""
GIVEN_RULE = "placement.given"
"""A reply that does not fit the pending question points to
a value the customer gave earlier; the question is asked afresh and offers it keep-or-change
(`Resume` of the active run with a placement `offered_at` it)."""
SAME_REQUEST_RULE = "answer.same_request"
"""The conversation's own question answered by asking again for what it is about."""
RESTATED_RULE = "answer.restated"
"""A free value that claims the whole message while the reading also reads it as a
request about the active objective (or `wants`): not delivered; the question is asked again,
saying we are already on it (`Reask(on_it=True)`)."""
RESTATED_REQUEST_RULE = "request.restated"
"""A typed request (or a tapped intent button, under its form rule id) for the active
objective's own intent while its run waits on a question and the conversation's own question
is not pending: not delivered and not asked "shall we continue it?" (it is already going on);
the question is asked again, saying we are already on it (`Reask(on_it=True)`)."""
ANOTHER_RULE = "request.another"
"""The active objective's intent asked for again for a different thing of the
same kind (a verified `Request.another`): at a question, its run ends without a stop line and
a new objective of the same intent starts (`Replace`); at a wait, the run is paused and the
new one starts (`PauseAndStart`); "after", the new one is queued."""
NOT_ONE_LEFT_RULE = "answer.not_one_left"
"""The message rules out options of the pending question but more than one
is left: the question is asked again; it is neither a stop nor a refusal of the objective."""
UNFIT_RULE = "answer.unfit"
"""A whole-message free value for a workflow question whose slot declares a pattern,
when no part of the message could satisfy that pattern (`answer_fit.py`): not delivered (it
would use up one of the workflow's attempts); the question is asked again, saying its answer
is still needed (`Reask(answer_needed=True)`). After `max_unfit_answers` such re-asks in a row
the message is delivered, so the workflow's own attempts and handoff take over."""
WITH_TEAM_RULE = "handed_off.posted"
"""A message about the objective that is with the team (or, with nothing
else going on, any message no other row takes) goes to its task; the reply says it is with the
team and that the customer can ask for something else meanwhile (`PostToTeam`)."""
WITH_TEAM_PERSON_RULE = "handed_off.person"
"""A request for a person while the objective is already with the team: the
message goes to its task; no second handoff."""
WITH_TEAM_STOP_RULE = "handed_off.stop"
"""`stop` with nothing else going on: a run waiting for a person is not
cancelled from the chat (`WRITE_IN_FLIGHT_STATUSES`); the message goes to its task."""
WITH_TEAM_FORM_RULE = "handed_off.form"
"""A tap on the objective's own intent (or topic), or, with nothing else
going on, any tap but another intent's button: the payload goes to its task."""
BY_BUTTON_ASKING_RULE = "asking.by_button"
"""The conversation's own question would be asked a third time in a row; it is asked
with its buttons and a way out (`Reask(by_button=True)`) instead."""
ANSWERING_RULES = frozenset({"answer", "form.answer", "control.stop", SAME_REQUEST_RULE})
"""Rules that answer the conversation's own question: it is closed whatever the action."""


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- actions ------------------------------------------------------------------------------


class StartEmergency(_Data):
    """Safety preempts: the pinned emergency graph starts with the turn."""

    kind: Literal["StartEmergency"] = "StartEmergency"
    source: Literal["button", "model", "screen"]


class StartVoiceHandoff(_Data):
    """Start the voice support graph with a route only when the issue is known."""

    kind: Literal["StartVoiceHandoff"] = "StartVoiceHandoff"
    route: str | None = None


class PostToAgent(_Data):
    """A person owns the chat: the turn goes to their task."""

    kind: Literal["PostToAgent"] = "PostToAgent"
    traversal_id: UUID


type TeamReply = Literal["with_team", "person", "stop"]
"""Which with-the-team line answers the customer (`config/conversation/messages.<lang>.yaml`)."""


class PostToTeam(_Data):
    """The objective waits for a team member nobody has picked up yet. The
    turn goes to its task; the reply says the request is with the team and the customer can
    ask for something else meanwhile. The bot keeps the chat."""

    kind: Literal["PostToTeam"] = "PostToTeam"
    traversal_id: UUID
    objective: UUID | None = None
    reply: TeamReply = "with_team"


class Deliver(_Data):
    """Deliver the turn to a run: an answer (`button` = option id, or `text`), or a wait's
    `turn` edge."""

    kind: Literal["Deliver"] = "Deliver"
    traversal_id: UUID
    text: str | None = None
    button: str | None = None
    to_check: bool = False
    """A typed option answer whose option is not said in the message
    (whole-message, or by ruling out the rest); `HandleTurn` checks it with the model
    (`choice_check`) before it reaches the run. Dispatch never delivers one unchecked."""


class Reask(_Data):
    """Show the pending question again (the conversation's own, else the active run's), or
    the menu when nothing is pending."""

    kind: Literal["Reask"] = "Reask"
    stale: bool = False
    """A tapped button no longer applies."""
    emergency: bool = False
    """No model answered: add the emergency button."""
    noted: bool = False
    """Requests were queued for after the active one."""
    by_button: bool = False
    """A typed yes was not taken as consent to a write: ask for the button (or the label)."""
    on_it: bool = False
    """The message restated what the active objective is doing: say we are already on
    it and still need the answer to its question."""
    answer_needed: bool = False
    """Nothing in the message could be the value the workflow's question asks for:
    say its answer is still needed."""
    already_noted: str | None = None
    """The intent of an objective already queued that was asked for again "after": say
    it is already on the list (nothing new is recorded)."""
    greeted: bool = False
    """The message only greeted us: a short greeting back, then what is
    pending; never "didn't understand"."""


class LanguageChange(_Data):
    """A reply-language control, never an answer or a workflow operation. None asks for a
    supported language without changing the active customer-facing language."""

    kind: Literal["LanguageChange"] = "LanguageChange"
    language: ReplyLanguage | None = None


class PersonUnavailable(_Data):
    """A person is not available for this; the question is shown again."""

    kind: Literal["PersonUnavailable"] = "PersonUnavailable"


class Help(_Data):
    """What we can help with (the catalog menu), then the question again."""

    kind: Literal["Help"] = "Help"


class CannotHelp(_Data):
    """A clear request no catalog intent serves; the question is shown again (the menu when
    nothing is pending)."""

    kind: Literal["CannotHelp"] = "CannotHelp"
    again: bool = False
    """The previous reply already showed the menu: it is shown with another lead-in, so the
    same menu is never sent twice in a row word for word."""


class Decline(_Data):
    """The guardrail policy's polite reply, then the pending question (the
    menu when nothing is pending). Nothing starts and no answer is taken."""

    kind: Literal["Decline"] = "Decline"
    topic: str | None = None
    """The restricted topic; None: the message was only abusive."""
    reply: str = ""
    """The policy's words for it (empty on turns stored before guardrail policies recorded them)."""
    policy_version: int | None = None
    """The version of the policy that decided."""
    again: bool = False
    """As `CannotHelp.again`."""


class Close(_Data):
    """The customer declines help or ends the chat with nothing in progress: a short polite
    close, no menu."""

    kind: Literal["Close"] = "Close"


class PassHumanRequest(_Data):
    """The active run's root graph allows a request for a person (`on_human_request`)."""

    kind: Literal["PassHumanRequest"] = "PassHumanRequest"
    traversal_id: UUID


class Jump(_Data):
    """Move the active run back to a menu it asked in this run (`menu`:
    `<graph>/<node>`); the placement keeps the option for it. Refused by the runtime → the
    pending question is asked again."""

    kind: Literal["Jump"] = "Jump"
    traversal_id: UUID
    menu: str


class Back(_Data):
    """`conversation.go_back`: move the active run back to the
    question it asked before the pending one (`runtime.jumps.previous_question`). Refused
    (none, or one behind a completed write): the menu is shown and the pending question
    stays; the run is never cancelled."""

    kind: Literal["Back"] = "Back"
    traversal_id: UUID


class Resume(_Data):
    """Make the run's objective active and show its question; the active objective, if any
    other, is paused first."""

    kind: Literal["Resume"] = "Resume"
    traversal_id: UUID


class Start(_Data):
    """Record an objective for `intent` and start its graph; nothing else is active."""

    kind: Literal["Start"] = "Start"
    intent: str
    details: dict[str, str] = Field(default_factory=dict)


class Cancel(_Data):
    kind: Literal["Cancel"] = "Cancel"
    traversal_id: UUID
    objective: UUID | None = None
    instead: bool = False
    """A stop alone with `stop_with_want` on: say it stopped without the workflow's
    title and ask what to do instead with the menu (unless the next objective is asked)."""
    then: Start | None = None
    """The same message asked for this: it starts once the run is stopped."""
    quiet: bool = False
    """A pressed option asked for `then`; the run is ended without saying
    it stopped (the customer did not ask to stop)."""


class Replace(_Data):
    """The active objective's intent asked for a different thing of the same
    kind. Its run is ended (the customer did not ask to stop: no stop line) and `start` begins
    a new objective of the same intent through the ordinary start path (placement, start
    inputs). The ended objective stays recallable like any finished one. A write in flight
    refuses it, as it refuses a stop. Unlike a stop, it may give way to a jump in the run."""

    kind: Literal["Replace"] = "Replace"
    traversal_id: UUID
    objective: UUID
    start: Start


class PauseAndStart(_Data):
    """ "Now": the active objective is paused (its run stays waiting) and a new one starts."""

    kind: Literal["PauseAndStart"] = "PauseAndStart"
    intent: str
    details: dict[str, str] = Field(default_factory=dict)


class Retry(_Data):
    """A new run of a failed objective, with its details."""

    kind: Literal["Retry"] = "Retry"
    objective: UUID
    intent: str
    now: bool = False
    """Pause the active objective first ("now" while another is active)."""


class StartObjective(_Data):
    """Start an objective that has no run (queued, or open after a start that failed)."""

    kind: Literal["StartObjective"] = "StartObjective"
    objective: UUID
    intent: str
    now: bool = False
    """Pause the active objective first ("now" while another is active)."""


class ConfirmRepeat(_Data):
    """Ask before continuing an objective of the same intent that is still open."""

    kind: Literal["ConfirmRepeat"] = "ConfirmRepeat"
    objective: UUID
    intent: str
    run: UUID | None = None
    now: bool = False


class Clarify(_Data):
    """Ask which topic the message is about (never guess)."""

    kind: Literal["Clarify"] = "Clarify"
    objectives: tuple[UUID, ...] = ()
    intents: tuple[str, ...] = ()


class MenuLead(StrEnum):
    """The line that leads the menu (`config/conversation/messages.<lang>.yaml`)."""

    PLAIN = "plain"
    UNCLEAR = "unclear"
    """The message was not understood (`menu_unclear`)."""
    UNCLEAR_AGAIN = "unclear_again"
    """Not understood again right after a menu (`menu_unclear_again`)."""
    ANYTHING_ELSE = "anything_else"
    """Nothing is open and an objective was just completed (`menu_more`)."""
    GREETING = "greeting"
    """The message only greeted us (`menu_greeting`)."""
    AGAIN = "again"
    """A greeting right after a menu (`menu_again`): never the same menu twice in a row."""


class Menu(_Data):
    kind: Literal["Menu"] = "Menu"
    lead: MenuLead = MenuLead.PLAIN
    person: bool = False
    """Say a person can be asked for (the active run's root graph allows it)."""


type Action = Annotated[
    StartEmergency
    | StartVoiceHandoff
    | PostToAgent
    | PostToTeam
    | Deliver
    | Reask
    | LanguageChange
    | PersonUnavailable
    | Help
    | CannotHelp
    | Decline
    | Close
    | PassHumanRequest
    | Jump
    | Back
    | Cancel
    | Replace
    | Resume
    | Start
    | PauseAndStart
    | Retry
    | StartObjective
    | ConfirmRepeat
    | Clarify
    | Menu,
    Field(discriminator="kind"),
]


class StartCause(StrEnum):
    """Why a plan starts a new run, for the line that introduces it: a new
    request, one switched to while another is paused, one in place of an ended one, or the
    same request again for a different thing."""

    NEW = "new"
    NOW = "now"
    INSTEAD = "instead"
    ANOTHER = "another"


def start_cause(action: Action) -> StartCause | None:
    """The cause of the run `action` starts from a typed or tapped message (None: it starts
    none)."""
    match action:
        case Start():
            return StartCause.NEW
        case PauseAndStart():
            return StartCause.NOW
        case Cancel(then=Start()):
            return StartCause.INSTEAD
        case Replace():
            return StartCause.ANOTHER
        case Retry(now=now) | StartObjective(now=now):
            return StartCause.NOW if now else StartCause.NEW
        case _:
            return None


# --- records ------------------------------------------------------------------------------


class RecordObjective(_Data):
    """Record an objective and queue it for after the active one ("also", "after this")."""

    kind: Literal["RecordObjective"] = "RecordObjective"
    intent: str
    details: dict[str, str] = Field(default_factory=dict)
    background: bool = False
    """The first new request kept beside a front objective while the lane is
    free: its run starts in the same turn, in the background, instead of waiting queued."""


class UpdateDetails(_Data):
    """`Objectives.amend` (a change the customer made to a detail)."""

    kind: Literal["UpdateDetails"] = "UpdateDetails"
    objective: UUID
    values: dict[str, str]


class EnqueueObjective(_Data):
    """Queue an existing objective (a failed one to retry after the active one)."""

    kind: Literal["EnqueueObjective"] = "EnqueueObjective"
    objective: UUID


class DropObjective(_Data):
    """Take an objective off the agenda (the customer declined to go on with it)."""

    kind: Literal["DropObjective"] = "DropObjective"
    objective: UUID


class EndObjective(_Data):
    """The customer refused a paused or queued objective. Its run (if
    any) is cancelled with no line and it leaves the agenda, so it is never offered back."""

    kind: Literal["EndObjective"] = "EndObjective"
    objective: UUID
    traversal_id: UUID | None = None


type Record = Annotated[
    RecordObjective | UpdateDetails | EnqueueObjective | DropObjective | EndObjective,
    Field(discriminator="kind"),
]


class Plan(_Data):
    rule: str
    """The rule-table id that decided the action (e.g. `answer`, `request.now`)."""
    action: Action
    records: tuple[Record, ...] = ()
    language: LanguageChange | None = None
    """A change of reply language asked for in the same message as the requests the action
    serves: said first, then the action runs. A message that asks only for the
    language has `LanguageChange` as its action instead."""
