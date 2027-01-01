"""The rule table: what happens to one turn, decided in code.

`decide` is pure: it reads the form match or the reading, the active run, the objective set,
the conversation's own pending question and the routable catalog, and returns a `Plan` naming
the rule that decided it. The model proposes; nothing here calls a model, the runtime or a
store (repeat matches are looked up by the caller before `decide`). Rows are tried in the
order they are written here; the first that applies decides the primary action.

Switching comes only from the reading (`now` pauses the active objective, `after` queues).
Explicit requests for a person can use the active graph's handoff or the configured voice
support graph.

A run waiting for a person decides in two phases. Once a team member picked its
task up, or when the customer asked for the person, the person owns the whole chat
(`human_owner`, `owner_agent`). Before that the objective is only "with the team"
(`handed_off`): it does not hold the active seat, other requests take the ordinary rows, and
only what is about it (or, with nothing else going on, what no other row takes) goes to its
task (`handed_off.*`). Hazard and the emergency button come first in both phases.

Consent to a write is never inferred: a confirmation that gates a write takes a yes or a no
only from a whole-message answer, with nothing else read in the message, above the consent
floor. Everything else asks the confirmation again, whatever the model returned. A
typed yes that passes is then taken as `typed_consent` says (`consent.py`): as read, only
after one more check (`answer.to_verify`, which the caller turns into `answer.verified` or
`answer.unverified` before anything runs), or never (`answer.form_only`).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID

from engine.conversation.answer_fit import could_fit, reads_as_words
from engine.conversation.consent import CONSENT_FLOOR, TypedConsent
from engine.conversation.evidence import part_of, said_in, words
from engine.conversation.form_match import FormKind, FormMatch
from engine.conversation.guardrails import GuardrailPolicy
from engine.conversation.objectives import Objective, ObjectiveSet, RepeatMatch
from engine.conversation.plan import (
    ANOTHER_RULE,
    ANSWERING_RULES,
    BY_BUTTON_ASKING_RULE,
    FORM_ONLY_RULE,
    NOT_ONE_LEFT_RULE,
    RESTATED_REQUEST_RULE,
    RESTATED_RULE,
    SAME_REQUEST_RULE,
    TO_VERIFY_RULE,
    UNFIT_RULE,
    WITH_TEAM_FORM_RULE,
    WITH_TEAM_PERSON_RULE,
    WITH_TEAM_RULE,
    WITH_TEAM_STOP_RULE,
    Back,
    Cancel,
    CannotHelp,
    Clarify,
    Close,
    ConfirmRepeat,
    Decline,
    Deliver,
    DropObjective,
    EndObjective,
    EnqueueObjective,
    Help,
    Jump,
    LanguageChange,
    Menu,
    MenuLead,
    PassHumanRequest,
    PauseAndStart,
    PersonUnavailable,
    Plan,
    PostToAgent,
    PostToTeam,
    Reask,
    Record,
    RecordObjective,
    Replace,
    Resume,
    Retry,
    Start,
    StartEmergency,
    StartObjective,
    StartVoiceHandoff,
    TeamReply,
    UpdateDetails,
)
from engine.conversation.reader import Read, Unread
from engine.conversation.reading import (
    NO_INTENT,
    Answer,
    AnswerKind,
    Change,
    Control,
    Missing,
    Reading,
    Request,
    When,
)
from engine.domain.conversation import AskingKind, ConversationQuestion
from engine.domain.language import language_code, supported_language
from engine.domain.outcome import NeedInput
from engine.domain.traversal import TraversalStatus
from engine.domain.values import JsonValue
from engine.routing.catalog import IntentEntry

CONFIRM = "CONFIRM"
COLLECT = "COLLECT"
YES = "yes"
NO = "no"


@dataclass(frozen=True, slots=True, kw_only=True)
class Thresholds:
    route: float = 0.75
    clarify: float = 0.45
    consent: float = CONSENT_FLOOR
    """The least confidence of a yes or no to a confirmation that gates a write; the
    same floor the `verified` consent check applies, so the two gates on one write agree."""
    max_unclear_turns: int = 2
    max_same_question: int = 2
    """The conversation's own question is asked this many times in a row in words; the
    next time, only with its buttons and a way out."""
    max_unfit_answers: int = 2
    """A workflow question is asked again this many times in a row for a message that
    cannot fit its slot's pattern; after that the message is delivered to the workflow."""
    # Greetings, stop with a want, refusal stops, choice
    # beside a request, go back and pressed labels read as messages always
    # apply; they are not switches.


@dataclass(frozen=True, slots=True, kw_only=True)
class ActiveRun:
    """The active objective and its live run."""

    objective: Objective
    traversal_id: UUID
    question: NeedInput | None
    """The run's pending question; None when it is at a wait (or running)."""
    asked_at: datetime | None = None
    allows_human_request: bool = False
    keeps_human_request_on_voice: bool = False
    """The active graph's handler takes priority over the pinned voice support graph."""
    gates_write: bool = False
    """A `yes` to its `CONFIRM` lets a write run (every `CONFIRM` for now)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HandedOff:
    """An objective of this conversation whose run waits for a team member nobody has picked
    up yet."""

    traversal_id: UUID
    objective: Objective | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleInput:
    form: FormMatch | None
    read: Read | Unread | None
    """None when the form matched (no model was called) or nothing was typed."""
    language_request: str | None = None
    """An isolated reply-language control supplied by the trusted voice channel."""
    screen_hit: bool = False
    voice_handoff_graph_id: str | None = None
    voice_handoff_routes: Mapping[str, str] = field(default_factory=dict)
    human_owner: UUID | None = None
    """The run whose person owns the chat (picked up, or asked for)."""
    handed_off: tuple[HandedOff, ...] = ()
    """This conversation's objectives with the team, the one in the active seat
    first. None of them is `active`."""
    active: ActiveRun | None
    asking: ConversationQuestion | None = None
    """The conversation's own pending question (a repeat to confirm, the next objective)."""
    objectives: ObjectiveSet
    intents: Mapping[str, IntentEntry]
    """Routable intents for this contact's channel (not the handoff or emergency graph)."""
    emergency_intents: frozenset[str] = frozenset()
    """The pinned emergency graph's intents for this channel. The menu offers their buttons
    beside `intents`; a tap on one starts the emergency, as the emergency button does."""
    repeats: Mapping[str, RepeatMatch] = field(default_factory=dict)
    """`Objectives.find_repeat` for each intent the turn asks for (absent: no match)."""
    text: str | None = None
    label_read: Read | None = None
    """The model's reading of a pressed option's label, read when the option leads
    straight to a reply (a placeholder) and `buttons_as_messages` is on."""
    customer_ref: str | None = None
    """The confirmed account: an objective of another account is never continued."""
    message_at: datetime
    unclear_turns: int = 0
    menu_turns: int = 0
    """Turns in a row whose reply showed the menu (not counting `help`): the next menu is
    led by another line, never resent word for word."""
    unfit_answers: int = 0
    """Turns in a row decided by `answer.unfit` just before this one."""
    thresholds: Thresholds = Thresholds()
    guardrails: GuardrailPolicy | None = None
    """The policy this turn was read with; a topic it does not list is ignored."""
    typed_consent: TypedConsent = TypedConsent.VERIFIED
    """How a typed yes to a confirmation that gates a write is taken (`consent.py`)."""


def decide(rin: RuleInput) -> Plan:
    return _lane(rin, _decide(rin))


def _decide(rin: RuleInput) -> Plan:
    if rin.form is not None:
        return _form(rin, rin.form)
    read = rin.read
    if isinstance(read, Read) and read.reading.hazard:
        return Plan(rule="hazard.model", action=StartEmergency(source="model"))
    if isinstance(read, Unread) and rin.screen_hit:
        return Plan(rule="hazard.screen", action=StartEmergency(source="screen"))
    if rin.human_owner is not None:
        return Plan(rule="owner_agent", action=PostToAgent(traversal_id=rin.human_owner))
    human_requested = isinstance(read, Read) and read.reading.control is Control.HUMAN
    if rin.language_request is not None and not human_requested:
        return language_plan(rin.language_request)
    if isinstance(read, Unread):
        if rin.handed_off and _idle(rin):
            # Nothing else is going on: the text goes to the team.
            return _post(rin.handed_off[0], WITH_TEAM_RULE)
        return Plan(rule="model_down", action=Reask(emergency=True))
    if read is None:
        return Plan(rule="empty", action=Reask())
    reading = read.reading
    if reading.requested_language is not None and reading.control is not Control.HUMAN:
        change = language_plan(reading.requested_language)
        rest = _beside_language(rin, reading)
        if rest is None:
            return change
        plan = _decide(replace(rin, read=replace(read, reading=rest)))
        return plan.model_copy(update={"language": change.action})
    if (
        reading.language is not None
        and language_code(reading.language) is not None
        and supported_language(reading.language) is None
        and reading.control is not Control.HUMAN
    ):
        return language_plan(reading.language)
    if rin.handed_off:
        # `another` is checked before the team rows read it (an unchecked one never takes a
        # request away from the objective with the team); `_apart` is idempotent.
        decided = _with_team(rin, _apart(rin, reading))
        if isinstance(decided, Plan):
            return decided
        reading = decided
    guarded = _guardrails(rin, reading)
    if isinstance(guarded, Plan):
        return guarded
    reading = guarded
    return _ending_refused(rin, reading, _bounded(rin, _reading(rin, reading)))


RESTRICTED_RULE = "guardrail.restricted"
ABUSE_RULE = "guardrail.abuse"


def _guardrails(rin: RuleInput, reading: Reading) -> Plan | Reading:
    """A restricted topic is declined whatever else the message asks, so
    nothing it carries reaches a workflow. A request for a person and a stop still stand; a stop
    loses its requests. Abuse never costs the customer their request: only a message with
    nothing else in it gets the calm reply."""
    policy = rin.guardrails
    if policy is None or reading.control is Control.HUMAN:
        return reading
    topic = reading.restricted
    reply = policy.reply_for(topic) if topic is not None else None
    if reply is not None:
        if reading.control is Control.STOP:
            return reading.model_copy(update={"requests": [], "changes": [], "missing": []})
        return Plan(rule=RESTRICTED_RULE, action=_decline(rin, policy, reply, topic))
    served = (
        reading.answer is not None
        or reading.control is not None
        or reading.changes
        or reading.refuses
        or reading.missing
        or any(r.intent in rin.intents or r.refers_to is not None for r in reading.requests)
    )
    if reading.abusive and not served:
        return Plan(rule=ABUSE_RULE, action=_decline(rin, policy, policy.abuse_reply))
    return reading


def _decline(
    rin: RuleInput, policy: GuardrailPolicy, reply: str, topic: str | None = None
) -> Decline:
    return Decline(topic=topic, reply=reply, policy_version=policy.version, again=_menu_again(rin))


REFUSED_PAUSED_RULE = "refused.paused"
"""A message that only refused a paused or queued objective."""


def _ending_refused(rin: RuleInput, reading: Reading, plan: Plan) -> Plan:
    """The message refuses a paused or queued objective
    (`refuses`, with words of the message): it ends quietly, whatever else the message does
    (its run is cancelled with no line and it leaves the agenda, so it is never offered back);
    the active one carries on. A refusal of the active objective is left to the stop and
    "instead" rows (a refusal read beside a "now" request is not taken as one: setting the
    active request aside for a moment pauses it). Never one with the team, or one the plan
    itself acts on. Checks the reading's structure and evidence only."""
    team = {h.objective.id.hex for h in rin.handed_off if h.objective is not None}
    refused = {r.objective for r in reading.refuses if said_in(r.quote, rin.text)} - team
    if not refused:
        return plan
    acted = {
        str(getattr(plan.action, name))
        for name in ("traversal_id", "objective")
        if getattr(plan.action, name, None) is not None
    }
    ended = tuple(
        EndObjective(objective=o.id, traversal_id=o.live_run)
        for o in _set_aside(rin.objectives)
        if o.id.hex in refused
        and str(o.id) not in acted
        and (o.live_run is None or str(o.live_run) not in acted)
    )
    if not ended:
        return plan
    if plan.rule in {"unclear", "unclear.menu"}:
        # The refusal was all there was to read: it was understood, so what is pending is
        # asked again (never "which of these", which would list the refused one).
        return Plan(rule=REFUSED_PAUSED_RULE, action=Reask(), records=(*ended, *plan.records))
    return plan.model_copy(update={"records": (*ended, *plan.records)})


def _beside_language(rin: RuleInput, reading: Reading) -> Reading | None:
    """What a message asks for beside its language request, read as it would be
    without it; None when that is nothing to act on (the language alone is changed).

    A request counts when the catalog serves it, or it names a listed objective, and it is
    read with enough confidence to act or ask on; one for an objective already set aside
    that the message does not support beside an answer is dropped first
    (`_unsupported_beside_answer`). A yes or no, and any answer to a question that gates a
    write, is dropped: beside a language request it is never taken as consent. Another
    answer is kept, so the requests beside it are noted and the run is not left."""
    rest = _unsupported_beside_answer(
        rin, reading.model_copy(update={"requested_language": None, "language": None})
    )
    if not any(
        r.confidence >= rin.thresholds.clarify
        and (r.intent in rin.intents or r.refers_to is not None)
        for r in rest.requests
    ):
        return None
    answer = rest.answer
    gated = rin.active is not None and rin.active.gates_write
    if answer is not None and (answer.kind is AnswerKind.CONFIRM or gated):
        return rest.model_copy(update={"answer": None})
    return rest


def _unsupported_beside_answer(rin: RuleInput, reading: Reading) -> Reading:
    """The value-answer rule for a message that also asks for a language. The words that ask for the
    language are in the message, so its answer is never the whole message and that rule's own test
    cannot hold. Here the answer to the pending question drops a request for an objective already
    set aside (paused or queued) when nothing of the message supports it: one whose only evidence is
    the value (`_value_only`), or beside a yes, a no or an option one with no evidence at all
    (`_unevidenced`). The objective stays where it was, so nothing is lost. A request for anything
    not yet on the agenda is kept."""
    answer = reading.answer
    if answer is None or not reading.requests or not _answer_pending(rin, answer):
        return reading
    if answer.kind is AnswerKind.VALUE:
        kept = [
            r
            for r in reading.requests
            if not (_on_agenda(rin, r) and _value_only(rin, r, answer.value))
        ]
        wants = reading.wants and bool(kept)
    else:
        kept = [r for r in reading.requests if not (_on_agenda(rin, r) and _unevidenced(rin, r))]
        wants = reading.wants
    if len(kept) == len(reading.requests):
        return reading
    return reading.model_copy(update={"requests": kept, "wants": wants})


def language_plan(requested: str) -> Plan:
    language = supported_language(requested)
    return Plan(
        rule="language.change" if language is not None else "language.unsupported",
        action=LanguageChange(language=language),
    )


# --- form ---------------------------------------------------------------------------------


def _form(rin: RuleInput, form: FormMatch) -> Plan:
    if form.kind is FormKind.HAZARD:
        return Plan(rule="form.hazard_button", action=StartEmergency(source="button"))
    if form.kind is FormKind.INTENT and form.argument in rin.emergency_intents:
        # The menu offers the emergency graph's own button: safety preempts,
        # so it starts at once, before a person who owns the chat or an active objective.
        return Plan(rule="form.emergency_intent", action=StartEmergency(source="button"))
    if rin.human_owner is not None:
        return Plan(rule="form.owner_agent", action=PostToAgent(traversal_id=rin.human_owner))
    if form.kind is FormKind.LANGUAGE:
        return language_plan(form.argument or "")
    if rin.handed_off:
        posted = _form_with_team(rin, form)
        if posted is not None:
            return posted
    match form.kind:
        case FormKind.BUTTON | FormKind.OPTION if form.traversal_id is None:
            return _answer_asking(rin, accept=form.option_id == YES, rule="form.answer")
        case FormKind.BUTTON | FormKind.OPTION:
            active = rin.active
            typed_before = (
                form.kind is FormKind.OPTION
                and active is not None
                and active.asked_at is not None
                and rin.message_at < active.asked_at
            )
            if (
                active is not None
                and active.traversal_id == form.traversal_id
                and active.question is not None
                and active.question.node_id == form.node_id
                and not typed_before
            ):
                if rin.label_read is not None:
                    routed = _label_routes(rin, active, rin.label_read.reading)
                    if routed is not None:
                        return routed
                rule = "form.button" if form.kind is FormKind.BUTTON else "form.option"
                return Plan(
                    rule=rule,
                    action=Deliver(traversal_id=active.traversal_id, button=form.option_id),
                )
            return Plan(rule="form.stale_button", action=Reask(stale=True))
        case FormKind.ANSWER:
            asking = rin.asking
            if asking is None or form.objective != asking.objective:
                return Plan(rule="form.stale_button", action=Reask(stale=True))
            return _answer_asking(rin, accept=form.accept, rule="form.answer")
        case FormKind.TOPIC:
            objective = form.objective
            if objective is None or _find(rin.objectives, objective) is None:
                return Plan(rule="form.stale_button", action=Reask(stale=True))
            request = Request(intent=NO_INTENT, refers_to=objective.hex, confidence=1.0)
            plan = _requests(rin, [request], (), rule_prefix="form.topic")
            return plan or Plan(rule="form.stale_button", action=Reask(stale=True))
        case FormKind.INTENT:
            # A conversation button never switches: with an objective
            # active, the tapped intent is queued for after it.
            request = Request(intent=form.argument or NO_INTENT, confidence=1.0)
            plan = _requests(rin, [request], (), rule_prefix="form.intent")
            return plan or Plan(rule="form.stale_button", action=Reask(stale=True))


def _label_routes(rin: RuleInput, active: ActiveRun, reading: Reading) -> Plan | None:
    """A pressed option whose run would only say something next is read as
    the words on it. When they ask for a person, the request goes the way a typed one does;
    when they ask, confidently, for another catalog intent, the run ends without its
    placeholder and that intent starts and asks its own questions. Otherwise None: the press
    is the answer it always was. The label is never read for a confirmation that gates a
    write (the manager checks it in the question's own graph)."""
    if reading.control is Control.HUMAN:
        handoff = _voice_handoff_plan(rin, reading)
        if handoff is not None:
            return handoff
        if active.allows_human_request:
            return Plan(
                rule="form.label_human",
                action=PassHumanRequest(traversal_id=active.traversal_id),
            )
        return Plan(rule="form.label_human_unavailable", action=PersonUnavailable())
    # The background request is already going on: a pressed option of the
    # front run is never read as asking for it again.
    lane = rin.objectives.background
    wanted = [
        r
        for r in reading.requests
        if r.confidence >= rin.thresholds.route
        and r.intent in rin.intents
        and r.intent != active.objective.intent
        and r.intent not in rin.repeats
        and (lane is None or r.intent != lane.intent)
    ]
    if not wanted:
        return None
    first = wanted[0]
    start = Start(intent=first.intent, details=_accepted(rin, first.intent, first.details))
    return Plan(
        rule="form.label_start",
        action=Cancel(
            traversal_id=active.traversal_id,
            objective=active.objective.id,
            then=start,
            quiet=True,
        ),
        records=_also(rin, wanted[1:]),
    )


def _form_with_team(rin: RuleInput, form: FormMatch) -> Plan | None:
    """With the team, a tap: the objective's own intent button or topic goes to its task;
    with nothing else going on, so does every tap but another intent's button (an old
    workflow button, a stale option). Another intent's button takes the ordinary rows."""
    target = None
    if form.kind is FormKind.INTENT:
        target = _team_for(rin, Request(intent=form.argument or NO_INTENT, confidence=1.0))
    elif form.kind is FormKind.TOPIC and form.objective is not None:
        topic = Request(intent=NO_INTENT, refers_to=form.objective.hex, confidence=1.0)
        target = _team_for(rin, topic)
    if target is None and _idle(rin) and form.kind is not FormKind.INTENT:
        target = rin.handed_off[0]
    return _post(target, WITH_TEAM_FORM_RULE) if target is not None else None


# --- with the team -----------------------------------------------------


def _idle(rin: RuleInput) -> bool:
    """No other objective is running and the conversation asks nothing."""
    return rin.active is None and rin.asking is None


def _team_for(rin: RuleInput, request: Request) -> HandedOff | None:
    """The objective with the team that `request` is about: it names it (with its own intent,
    or no catalog intent), or names none and asks for its intent. A request for another
    catalog intent that names it is a new request."""
    for handed in rin.handed_off:
        objective = handed.objective
        if objective is None or _apart_from(request, objective):
            # A request for a different thing than the one with the team is a new one.
            continue
        if request.refers_to == objective.id.hex and (
            request.intent == objective.intent or request.intent not in rin.intents
        ):
            return handed
        if request.refers_to is None and request.intent == objective.intent:
            return handed
    return None


def _post(handed: HandedOff, rule: str, reply: TeamReply = "with_team") -> Plan:
    objective = handed.objective.id if handed.objective is not None else None
    return Plan(
        rule=rule,
        action=PostToTeam(traversal_id=handed.traversal_id, objective=objective, reply=reply),
    )


def _with_team(rin: RuleInput, reading: Reading) -> Plan | Reading:
    """With the team, a typed message. A request for a person is already met: it goes to
    the task (no second handoff). Requests and changes about the objective with the team are
    taken out of the reading: they go to its task and never start, resume or deliver to its
    run. What is left takes the ordinary rows when it asks for something else (a request for
    a catalog intent or another objective, a change of another objective, `help`), or when
    another objective runs or the conversation asks something; otherwise the message goes to
    the task. `stop` with nothing else going on is not a cancel: the run waits for a person
    and is not cancelled from the chat; it goes to the task."""
    idle = _idle(rin)
    first = rin.handed_off[0]
    if reading.control is Control.HUMAN:
        return _post(first, WITH_TEAM_PERSON_RULE, "person")
    if reading.control is Control.STOP and idle:
        return _post(first, WITH_TEAM_STOP_RULE, "stop")
    team_ids = {h.objective.id.hex for h in rin.handed_off if h.objective is not None}
    about = [(r, h) for r in reading.requests if (h := _team_for(rin, r)) is not None]
    about_requests = [r for r, _ in about]
    requests = [r for r in reading.requests if r not in about_requests]
    changes = [c for c in reading.changes if c.objective not in team_ids]
    target = about[0][1] if about else first
    rest = reading.model_copy(update={"requests": requests, "changes": changes})
    others = bool(changes) or any(
        r.confidence >= rin.thresholds.route
        and (r.intent in rin.intents or _find(rin.objectives, _uuid(r.refers_to)) is not None)
        for r in requests
    )
    if idle:
        if others or reading.control is Control.HELP:
            return rest
        return _post(target, WITH_TEAM_RULE)
    if about and not others and reading.answer is None and reading.control is None:
        return _post(target, WITH_TEAM_RULE)
    return rest


# --- reading ------------------------------------------------------------------------------


def _reading(rin: RuleInput, reading: Reading) -> Plan:
    refused = {r.intent for r in reading.requests if r.when is When.INSTEAD}
    reading = _timed(rin, reading)
    reading = _apart(rin, reading)
    reading = _value_answers(rin, reading)
    reading = _corrections(rin, reading)
    reading = _unrefer_refused(rin, reading)
    reading = _switch_beside_ruling_out(rin, reading, refused=refused)
    eliminated = _by_elimination(rin, reading, refused=refused)
    if eliminated is not None:
        return eliminated
    control = _control(rin, reading)
    if control is not None:
        return control
    replaced = _another(rin, reading)
    if replaced is not None:
        return replaced
    same = _same_request(rin, reading)
    if same is not None:
        return same
    restated = _restated(rin, reading)
    if restated is not None:
        return restated
    answered = None if _echoed_request(rin, reading) else _answer(rin, reading)
    if answered is not None and answered.rule == "answer":
        # Changes beside an answer are kept; requests are queued for after it, never run now.
        also = _changes(rin, reading) + _also(rin, reading.requests)
        return Plan(rule=answered.rule, action=answered.action, records=answered.records + also)
    if answered is not None and not _says_more(reading):
        return answered
    waited = _wait_turn(rin, reading.requests)
    if waited is not None:
        return waited
    records = _changes(rin, reading)
    requested = _requests(
        rin,
        _besides_changes(rin, reading),
        tuple(reading.missing),
        records=records,
        wants=reading.wants,
    )
    if requested is not None:
        return requested
    if records:
        return Plan(rule="changes", action=Reask(), records=records)
    if answered is not None:
        return answered
    if _greets_only(rin, reading):
        return _greeting(rin)
    return _unclear(rin, reading.requests, records)


def _greets_only(rin: RuleInput, reading: Reading) -> bool:
    """The message greets us and nothing else is read in it (a request too unsure to
    clarify does not count)."""
    return (
        reading.greets
        and reading.answer is None
        and reading.control is None
        and not (reading.changes or reading.missing or reading.asks or reading.wants)
        and all(r.confidence < rin.thresholds.clarify for r in reading.requests)
    )


def _greeting(rin: RuleInput) -> Plan:
    """A greeting alone. With a question pending (the conversation's own or the active
    run's) it is asked again after a short greeting; otherwise the menu, led by a welcome
    (another line right after a menu). Never counted as unclear."""
    active = rin.active
    if rin.asking is not None or (active is not None and active.question is not None):
        return Plan(rule="greeting.reask", action=Reask(greeted=True))
    lead = MenuLead.AGAIN if _menu_again(rin) else MenuLead.GREETING
    return Plan(rule="greeting.menu", action=Menu(lead=lead))


def _besides_changes(rin: RuleInput, reading: Reading) -> list[Request]:
    """A request about an objective the same message changes is that change (the
    model read "make that the September one" both ways); it does not start or switch. A
    request that names no objective is that change too when it is for the changed
    objective's intent and every detail it gives is a value the change sets."""
    changed = {change.objective: change for change in reading.changes}

    def is_change(request: Request) -> bool:
        if request.refers_to is not None:
            return request.refers_to in changed
        for change in changed.values():
            target = _find(rin.objectives, _uuid(change.objective))
            if (
                target is not None
                and target.intent == request.intent
                and request.details
                and request.details.items() <= change.set.items()
            ):
                return True
        return False

    return [r for r in reading.requests if not is_change(r)]


def _corrections(rin: RuleInput, reading: Reading) -> Reading:
    """A request for an objective on the agenda (paused or queued) of the same intent,
    giving a detail that objective already holds with another value, is a correction of it
    ("make that the September one", "nahi, September ka"): read as that change, not as a
    request to start or switch to it. Compares the reading's structure with the stored
    details; reads no meaning from the words."""
    agenda: dict[UUID, Objective] = {o.id: o for o in _set_aside(rin.objectives)}
    changed = {change.objective for change in reading.changes}
    extra: list[Change] = []
    kept: list[Request] = []
    for request in reading.requests:
        target_id = _uuid(request.refers_to)
        target = agenda.get(target_id) if target_id is not None else None
        if (
            target is not None
            and target.intent == request.intent
            and _same_account(target, rin.customer_ref)
            and _contradicts(target.details, request.details)
        ):
            if target.id.hex not in changed and request.refers_to not in changed:
                extra.append(Change(objective=target.id.hex, set=dict(request.details)))
                changed.add(target.id.hex)
            continue
        kept.append(request)
    if len(kept) == len(reading.requests):
        return reading
    return reading.model_copy(update={"requests": kept, "changes": [*reading.changes, *extra]})


def _switch_beside_ruling_out(rin: RuleInput, reading: Reading, *, refused: set[str]) -> Reading:
    """An answer that rules out options (`excludes`) in only a
    part of the message (`whole_message` false), beside a confident request wanted now for
    another routable intent, is not taken: the rest of the message asks to move on now, so
    the request switches (the run is paused and offered back, nothing is lost) and no option
    is picked for the customer. A request the reading marked "instead" does not count (there
    the answer stands), nor one for later (it is queued beside the
    answer). Checks the reading's structure only; reads no meaning from the words."""
    active = rin.active
    answer = reading.answer
    if active is None or answer is None or not answer.excludes or answer.whole_message:
        return reading
    if any(
        r.when is When.NOW
        and r.intent not in refused
        and r.intent in rin.intents
        and r.intent != active.objective.intent
        and r.confidence >= rin.thresholds.route
        for r in reading.requests
    ):
        return reading.model_copy(update={"answer": None})
    return reading


def _by_elimination(rin: RuleInput, reading: Reading, *, refused: set[str]) -> Plan | None:
    """The message rules out options of the active run's
    pending question (`answer.excludes`, with `answer.quote` words of the message). When
    exactly one offered option is left and it is the answer's value, that is the answer: it is
    delivered before a stop or a refusal is considered, and the requests the
    reading marked `instead` (the same words, read as a refusal) are not queued. When more
    than one is left, the question is asked again: neither a stop nor a refusal. Only a
    question with options that does not gate a write, with the conversation's own question
    not pending; a request for a person, help, repeat or back keeps its row. Set arithmetic
    on the live option ids and the quote check only; reads no meaning from the words."""
    active = rin.active
    answer = reading.answer
    if (
        active is None
        or rin.asking is not None
        or active.question is None
        or active.gates_write
        or reading.control not in (None, Control.STOP)
        or answer is None
        or answer.kind is not AnswerKind.CHOICE
        or not answer.excludes
        or answer.confidence < rin.thresholds.route
        or not said_in(answer.quote or "", rin.text)
        or (active.asked_at is not None and rin.message_at < active.asked_at)
    ):
        return None
    question = active.question
    options = {o.id for o in question.options}
    excluded = set(answer.excludes)
    if question.node_type == CONFIRM or not options or not excluded <= options:
        return None
    left = options - excluded
    if left == {answer.value}:
        kept = [r for r in reading.requests if r.intent not in refused]
        to_check = _unnamed(rin, question, answer.value)
        return Plan(
            rule="answer",
            action=Deliver(
                traversal_id=active.traversal_id, button=answer.value, to_check=to_check
            ),
            records=_changes(rin, reading) + _also(rin, kept),
        )
    if len(left) > 1:
        kept = [r for r in reading.requests if r.intent not in refused]
        return Plan(
            rule=NOT_ONE_LEFT_RULE,
            action=Reask(),
            records=_changes(rin, reading) + _also(rin, kept),
        )
    return None


def _timed(rin: RuleInput, reading: Reading) -> Reading:
    """A request is wanted now unless this message
    shows otherwise. `after` (later, or as well as what is in progress: the current one goes
    on first) and `instead` (ends the active objective) stand only when `when_quote` is a part
    of the message, shorter than all of it: the words that defer or refuse are not also the
    words that ask (one phrase is not both). Otherwise the request is read as `now`: a
    switch pauses the active objective, which is offered again afterwards, so nothing the
    customer did is lost. Every row after this sees
    one timing. Checks the model's evidence only; reads no meaning from the words."""

    def timed(request: Request) -> Request:
        if request.when is When.AFTER and not part_of(request.when_quote, rin.text):
            return request.model_copy(update={"when": When.NOW})
        if request.when is When.INSTEAD and not part_of(request.when_quote, rin.text):
            return request.model_copy(update={"when": When.NOW})
        return request

    requests = [timed(r) for r in reading.requests]
    if requests == reading.requests:
        return reading
    return reading.model_copy(update={"requests": requests})


def _value_answers(rin: RuleInput, reading: Reading) -> Reading:
    """An answer that fits the run's pending question
    wins over a request this message does not support. Two shapes:

    - a free value that is all of the message: a request whose only evidence is that same
      value (`_value_only`) is dropped, and a `wants` beside only such requests with it;
    - any other answer that claims the whole message (a yes or a no, an option): a request
      for an objective already on the agenda (paused or queued) that nothing in the message
      supports (`_unevidenced`) is dropped; `wants` is kept, as consent reads it.

    The value is then delivered (a yes to a question that gates a write still takes the
    consent rows) and nothing else starts, is switched to or is queued. A message that also
    asks for something in words of its own keeps every other row.
    Compares the reading's structure and quoted evidence with the message; reads no meaning
    from the words."""
    answer = reading.answer
    if answer is None or not reading.requests or not _answer_pending(rin, answer):
        return reading
    if answer.kind is AnswerKind.VALUE:
        if rin.text is None or words(rin.text) != words(answer.value):
            return reading
        kept = [r for r in reading.requests if not _value_only(rin, r, answer.value)]
        wants = reading.wants and bool(kept)
    elif answer.whole_message:
        kept = [r for r in reading.requests if not (_on_agenda(rin, r) and _unevidenced(rin, r))]
        wants = reading.wants
    else:
        return reading
    if len(kept) == len(reading.requests):
        return reading
    return reading.model_copy(update={"requests": kept, "wants": wants})


def _answer_pending(rin: RuleInput, answer: Answer) -> bool:
    """The answer is confident, fits the run's pending question and is newer than it."""
    active = rin.active
    if rin.asking is not None or active is None or active.question is None:
        return False
    if answer.confidence < rin.thresholds.route or not _fits(answer, active.question):
        return False
    return active.asked_at is None or rin.message_at >= active.asked_at


def _on_agenda(rin: RuleInput, request: Request) -> bool:
    """The request is for a paused or queued objective: it names one, or names none and
    its intent is that of one (the repeat the turn found for it)."""
    waiting = {o.id for o in _set_aside(rin.objectives)}
    named = _uuid(request.refers_to)
    if named is not None:
        return named in waiting
    repeat = rin.repeats.get(request.intent)
    return repeat is not None and repeat.objective.id in waiting


def _unevidenced(rin: RuleInput, request: Request) -> bool:
    """Nothing in the message is evidence for the request: no `another`, no `when_quote`
    that is a part of the message (as `_timed` reads it), and no detail said in the message."""
    if request.another is not None or part_of(request.when_quote, rin.text):
        return False
    return not any(said_in(v, rin.text) for v in request.details.values())


def _value_only(rin: RuleInput, request: Request, value: str) -> bool:
    """The request quotes nothing of its own beside `value`: no other-target words
    (`another`), no timing evidence (`when_quote` a part of the message, as `_timed` reads it),
    every detail it gives is inside the value, and the value has no plain word
    (`answer_fit.reads_as_words`) or every word of it is one of the request's details. A
    value in plain words that no detail claims is read as words that ask (the choice-beside-request
    rule decides)."""
    if request.another is not None or part_of(request.when_quote, rin.text):
        return False
    said = set(words(value))
    detailed = {w for v in request.details.values() for w in words(v)}
    if not detailed <= said:
        return False
    return not reads_as_words(value) or (bool(detailed) and said <= detailed)


def _apart(rin: RuleInput, reading: Reading) -> Reading:
    """A request's `another` (the same intent as a listed objective, for a
    different thing of the same kind) is kept only when the objective is listed, has the
    request's intent, the intent is routable, the request is confident and `another.quote`
    is words of this message; then the request no longer refers to that objective (it is a
    new one). Otherwise `another` is dropped and the request reads as it did before `another`
    existed. Checks the model's structure and evidence only."""

    def apart(request: Request) -> Request:
        another = request.another
        if another is None:
            return request
        target = _find(rin.objectives, _uuid(another.objective)) or next(
            (
                h.objective
                for h in rin.handed_off
                if h.objective is not None and h.objective.id.hex == another.objective
            ),
            None,
        )
        if (
            target is not None
            and target.intent == request.intent
            and request.intent in rin.intents
            and request.confidence >= rin.thresholds.route
            and said_in(another.quote, rin.text)
        ):
            refers_to = None if request.refers_to == another.objective else request.refers_to
            return request.model_copy(update={"refers_to": refers_to})
        return request.model_copy(update={"another": None})

    requests = [apart(r) for r in reading.requests]
    if requests == reading.requests:
        return reading
    return reading.model_copy(update={"requests": requests})


def _apart_from(request: Request, objective: Objective) -> bool:
    """The request is verified (`_apart`) to be for a different thing than `objective`."""
    return request.another is not None and request.another.objective == objective.id.hex


def _another(rin: RuleInput, reading: Reading) -> Plan | None:
    """No confirmation first. A confident request for the
    active objective's intent, verified as being for a different thing of the same kind:
    - at a question that does not gate a write, "now" (or "instead"): the run ends with no
      stop line and a new objective of the same intent starts from this message (`Replace`);
    - at a question that gates a write: not here (the confirmation is asked again, as
      mixed messages are refused at a gated write);
    - at a wait: the run is paused (a message never cancels a wait) and the
      new objective starts (`PauseAndStart`);
    - "after": the new objective is queued.
    Never while the conversation's own question is pending. Later requests are queued."""
    active = rin.active
    if active is None or rin.asking is not None:
        return None
    confident = [r for r in reading.requests if r.confidence >= rin.thresholds.route]
    first = next((r for r in confident if _apart_from(r, active.objective)), None)
    if first is None:
        return None
    rest = _also(rin, [r for r in confident if r is not first])
    details = _accepted(rin, first.intent, first.details)
    if first.when is When.AFTER:
        return Plan(
            rule="request.after",
            action=Reask(noted=True),
            records=(RecordObjective(intent=first.intent, details=details), *rest),
        )
    if active.question is None:
        return Plan(
            rule=ANOTHER_RULE,
            action=PauseAndStart(intent=first.intent, details=details),
            records=rest,
        )
    if active.gates_write:
        return None
    return Plan(
        rule=ANOTHER_RULE,
        action=Replace(
            traversal_id=active.traversal_id,
            objective=active.objective.id,
            start=Start(intent=first.intent, details=details),
        ),
        records=rest,
    )


def _unrefer_refused(rin: RuleInput, reading: Reading) -> Reading:
    """A request of another intent wanted `instead` of the active
    objective is about leaving it, so its `refers_to` naming that refused objective is
    dropped: the request is a fresh one (stop and start, or start without reading the
    refused run's details), never a follow-up of what the customer refuses."""
    active = rin.active
    if active is None:
        return reading
    refused = active.objective

    def refuses(r: Request) -> bool:
        return (
            r.when is When.INSTEAD
            and r.refers_to == refused.id.hex
            and r.intent in rin.intents
            and r.intent != refused.intent
        )

    if not any(refuses(r) for r in reading.requests):
        return reading
    requests = [
        r.model_copy(update={"refers_to": None}) if refuses(r) else r for r in reading.requests
    ]
    return reading.model_copy(update={"requests": requests})


def _contradicts(held: Mapping[str, JsonValue], given: Mapping[str, str]) -> bool:
    """`given` sets a name `held` already has to another value."""

    def plain(value: JsonValue) -> str:
        return " ".join(str(value).lower().split())

    return any(name in held and plain(value) != plain(held[name]) for name, value in given.items())


def _control(rin: RuleInput, reading: Reading) -> Plan | None:
    active = rin.active
    match reading.control:
        case None:
            return _refused(rin, reading)
        case Control.STOP:
            alone = _nothing_else(reading)
            if rin.asking is not None:
                # "No, never mind" to the conversation's own question declines it; it does
                # not stop the active workflow.
                return _answer_asking(rin, accept=False, rule="control.stop", decisive=alone)
            if active is None:
                # Nothing in progress, so declining help or saying goodbye ends the
                # exchange politely; the menu is not sent again.
                return Plan(rule="control.close", action=Close())
            if active.gates_write and active.question is not None and not alone:
                # A stop read beside anything else never declines a gated write.
                return Plan(rule="control.not_whole", action=Reask())
            return _stop_instead(rin, active, reading)
        case Control.HUMAN:
            handoff = _voice_handoff_plan(rin, reading)
            if handoff is not None:
                return handoff
            if active is not None and active.allows_human_request:
                return Plan(
                    rule="control.human_passed",
                    action=PassHumanRequest(traversal_id=active.traversal_id),
                )
            return Plan(rule="control.human_unavailable", action=PersonUnavailable())
        case Control.HELP:
            return Plan(rule="control.help", action=Help())
        case Control.REPEAT:
            return Plan(rule="control.repeat", action=Reask())
        case Control.BACK:
            return _back(rin)


def _voice_handoff_plan(rin: RuleInput, reading: Reading) -> Plan | None:
    """Use the pinned support graph unless the active workflow handles the call itself."""
    active = rin.active
    if rin.voice_handoff_graph_id is None or (
        active is not None and active.keeps_human_request_on_voice
    ):
        return None
    if active is not None and active.objective.intent == rin.voice_handoff_graph_id:
        return Plan(rule="control.voice_handoff_reask", action=Reask())
    return Plan(
        rule="control.voice_handoff",
        action=StartVoiceHandoff(route=_voice_handoff_route(rin, reading)),
    )


def _voice_handoff_route(rin: RuleInput, reading: Reading) -> str | None:
    requests = {
        request.intent for request in reading.requests if request.confidence >= rin.thresholds.route
    }
    if requests:
        routes = {rin.voice_handoff_routes.get(intent) for intent in requests}
        return next(iter(routes)) if len(routes) == 1 else None
    if rin.active is None or rin.active.objective.intent is None:
        return None
    return rin.voice_handoff_routes.get(rin.active.objective.intent)


def _back(rin: RuleInput) -> Plan:
    """Going back returns to the previous
    question of the run asking one; with no run asking, the menu. Never a cancel."""
    active = rin.active
    if active is not None and active.question is not None and rin.asking is None:
        return Plan(rule="control.back", action=Back(traversal_id=active.traversal_id))
    return Plan(rule="control.back_menu", action=Menu())


def _refused(rin: RuleInput, reading: Reading) -> Plan | None:
    """A request wanted instead of the active objective (`when: instead`, the
    customer refuses what the run is for) stops the run and starts it. Never at the
    conversation's own question, never at a gated write, never a bare stop."""
    active = rin.active
    if active is None or rin.asking is not None or active.gates_write:
        return None
    if not any(r.when is When.INSTEAD for r in reading.requests):
        return None
    plan = _stop_instead(rin, active, reading)
    return plan if plan.rule == "control.stop_start" else None


def _stop_instead(rin: RuleInput, active: ActiveRun, reading: Reading) -> Plan:
    """A stop that also asks, confidently, for a new catalog intent (not the
    stopped one, not one already open) stops the run and starts it; later requests are
    queued after it. A stop with no such request stops the run and asks what to do instead."""
    wanted = [
        r
        for r in reading.requests
        if r.confidence >= rin.thresholds.route
        and r.refers_to is None
        and r.intent in rin.intents
        and r.intent != active.objective.intent
        and r.intent not in rin.repeats
    ]
    if not wanted:
        return Plan(
            rule="control.stop",
            action=Cancel(
                traversal_id=active.traversal_id, objective=active.objective.id, instead=True
            ),
        )
    first = wanted[0]
    start = Start(intent=first.intent, details=_accepted(rin, first.intent, first.details))
    return Plan(
        rule="control.stop_start",
        action=Cancel(traversal_id=active.traversal_id, objective=active.objective.id, then=start),
        records=_also(rin, wanted[1:]),
    )


def _whole_value(rin: RuleInput, reading: Reading) -> bool:
    """The reading's answer is a free value that claims the whole message (its flag, or the
    value is the message itself)."""
    answer = reading.answer
    if answer is None or answer.kind is not AnswerKind.VALUE:
        return False
    if answer.whole_message:
        return True
    return rin.text is not None and " ".join(answer.value.split()) == " ".join(rin.text.split())


def _echoed_request(rin: RuleInput, reading: Reading) -> bool:
    """A free value that is the whole message, read also as a request for another
    objective. Both claim the same words, so the value is not taken: the request decides
    (an unsure request is clarified, never guessed). A value given beside a request
    ("12345, then my balance") is still an answer."""
    if not _whole_value(rin, reading):
        return False
    return any(not _restates_active(rin, r) for r in reading.requests)


def _restated(rin: RuleInput, reading: Reading) -> Plan | None:
    """A free value that claims the whole message, while the same reading says the
    message asks for something (a request about the objective whose question is pending, or
    `wants` with no request at all). The message restates what is already being done; it
    does not supply the value asked for, so it is never delivered (a non-answer would use up
    one of the workflow's attempts). We say we are already on it and ask the question again.
    Requests about another objective are the choice-beside-request rule's. Only a question that
    takes a free value is concerned (a value never fits a confirmation or a choice, whose rows are
    unchanged); a request that carries the value as one of its details does give it. Only the
    reading's structure is compared."""
    active = rin.active
    if active is None or active.question is None or rin.asking is not None:
        return None
    question = active.question
    if question.node_type != COLLECT or question.options:
        return None
    if not _whole_value(rin, reading) or not (reading.requests or reading.wants):
        return None
    if not all(_restates_active(rin, r) for r in reading.requests):
        return None
    answer = reading.answer
    if answer is not None and _claimed(answer.value, (), reading.requests):
        return None
    return Plan(rule=RESTATED_RULE, action=Reask(on_it=True))


def reads_again(rin: RuleInput, plan: Plan) -> bool:
    """The plans the deeper reading checks before they stand. "Restated" (we're already on
    it, the question again), and an answer delivered beside a request for the active
    objective's own intent that the reading did not mark as another one: the message both
    answers the question and asks for the workflow again, which may mean another one of its
    kind (another month or item) rather than the answer. Only the reading's structure is
    compared."""
    if plan.rule == RESTATED_REQUEST_RULE:
        return True
    read = rin.read
    if plan.rule != "answer" or not isinstance(read, Read) or rin.active is None:
        return False
    reading = _apart(rin, read.reading)
    return reading.answer is not None and any(_restates_active(rin, r) for r in reading.requests)


def _restates_active(rin: RuleInput, request: Request) -> bool:
    """A request for the active objective's own intent, naming no objective or that one."""
    active = rin.active
    return (
        active is not None
        and request.intent == active.objective.intent
        and request.refers_to in (None, active.objective.id.hex)
        and not _apart_from(request, active.objective)
    )


def _says_more(reading: Reading) -> bool:
    return bool(reading.requests or reading.changes)


def _answer(rin: RuleInput, reading: Reading) -> Plan | None:
    """The conversation's own question is pending before the run's (it was asked
    last); with neither pending, an answer is ignored."""
    answer = reading.answer
    if answer is None:
        return None
    asking = rin.asking
    if asking is not None:
        if answer.kind is not AnswerKind.CONFIRM or answer.value not in {YES, NO}:
            return Plan(rule="answer.not_fitting", action=Reask())
        if answer.confidence < rin.thresholds.route:
            return Plan(rule="answer.not_fitting", action=Reask())
        if rin.message_at < asking.asked_at:
            return Plan(rule="answer.stale", action=Reask())
        unsupported = _unsupported(rin, reading)
        if unsupported is not None:
            return Plan(rule=unsupported, action=Reask())
        return _answer_asking(
            rin, accept=answer.value == YES, rule="answer", decisive=_consents(rin, reading)
        )
    active = rin.active
    if active is None or active.question is None:
        return None
    question = active.question
    if answer.confidence < rin.thresholds.route or not _fits(answer, question):
        return Plan(rule="answer.not_fitting", action=Reask())
    if active.asked_at is not None and rin.message_at < active.asked_at:
        return Plan(rule="answer.stale", action=Reask())
    unsupported = _unsupported(rin, reading)
    if unsupported is not None:
        return Plan(rule=unsupported, action=Reask())
    if question.node_type == CONFIRM and active.gates_write:
        if not _consents(rin, reading):
            return Plan(rule="answer.not_whole", action=Reask())
        if answer.value == YES and rin.typed_consent is TypedConsent.FORM_ONLY:
            return Plan(rule=FORM_ONLY_RULE, action=Reask(by_button=True))
        if answer.value == YES and rin.typed_consent is TypedConsent.VERIFIED:
            return Plan(
                rule=TO_VERIFY_RULE,
                action=Deliver(traversal_id=active.traversal_id, button=YES),
            )
    if _unfit(rin, answer, question):
        return Plan(rule=UNFIT_RULE, action=Reask(answer_needed=True))
    if answer.kind is AnswerKind.VALUE:
        deliver = Deliver(traversal_id=active.traversal_id, text=answer.value)
    else:
        to_check = (
            answer.kind is AnswerKind.CHOICE
            and answer.whole_message
            and _unnamed(rin, question, answer.value)
        )
        deliver = Deliver(traversal_id=active.traversal_id, button=answer.value, to_check=to_check)
    return Plan(rule="answer", action=deliver)


def _unnamed(rin: RuleInput, question: NeedInput, value: str) -> bool:
    """An option answer of a run's menu (not a confirmation) whose
    option label is not said in the message. The reading alone chose it (other words,
    another language, or by ruling out the rest), so it is checked by the model before it is
    delivered (`Deliver.to_check`); nothing is chosen for the customer on an unchecked
    reading. Compares the label with the message's words; reads no meaning from them."""
    if question.node_type == CONFIRM:
        return False
    label = next((o.label for o in question.options if o.id == value), None)
    return label is None or not said_in(label, rin.text)


def _same_request(rin: RuleInput, reading: Reading) -> Plan | None:
    """While the conversation's own question is pending, a message that asks again for
    exactly what that question is about answers it: the request alone, or beside a yes,
    agrees; beside a no it declines. Nothing else may be read in it (no
    other request, no change, no question of its own, no detail the request adds), else the
    other rows decide. Only the reading's structure is compared with the question.

    This never touches a write: the question is the conversation's own and gates none, and
    `_answer_asking` never delivers to a run (the workflow that starts or resumes asks its
    own confirmation, under the consent rules and `typed_consent`). A decline that would end a
    paused run still needs consent, which a message with a request never gives."""
    asking = rin.asking
    if asking is None or not reading.requests or reading.changes or reading.asks:
        return None
    if rin.message_at < asking.asked_at:
        return None
    if any(m.for_ != asking.intent for m in reading.missing):
        return None
    if not all(_asks_again(rin, asking, r) for r in reading.requests):
        return None
    answer = reading.answer
    if answer is None:
        accept = True
    elif (
        answer.kind is AnswerKind.CONFIRM
        and answer.value in {YES, NO}
        and answer.confidence >= rin.thresholds.route
    ):
        accept = answer.value == YES
    else:
        return None
    return _answer_asking(rin, accept=accept, rule=SAME_REQUEST_RULE, decisive=False)


def _asks_again(rin: RuleInput, asking: ConversationQuestion, request: Request) -> bool:
    """A confident request for the question's own intent, naming no objective or the
    question's objective, with no accepted detail of its own (a plain re-statement)."""
    return (
        asking.intent is not None
        and request.intent == asking.intent
        and request.confidence >= rin.thresholds.route
        and request.refers_to in (None, asking.objective.hex)
        and not _accepted(rin, request.intent, request.details)
    )


def _bounded(rin: RuleInput, plan: Plan) -> Plan:
    """The conversation's own question is not asked a third time in a row in words.
    When it has been shown `max_same_question` times and the plan would show it again (a
    re-ask that keeps it pending, or the same repeat question about its objective), it is
    shown with its Yes/No buttons and the line asking to tap one (`Reask(by_button=True)`),
    which also offers No as the way out. A plan that answers it is left as it is."""
    asking = rin.asking
    if (
        asking is None
        or asking.times_asked < rin.thresholds.max_same_question
        or plan.rule in ANSWERING_RULES
    ):
        return plan
    action = plan.action
    if isinstance(action, ConfirmRepeat) and action.objective == asking.objective:
        return Plan(rule=BY_BUTTON_ASKING_RULE, action=Reask(by_button=True), records=plan.records)
    if isinstance(action, Reask) and not action.by_button and not action.stale:
        return Plan(
            rule=BY_BUTTON_ASKING_RULE,
            action=action.model_copy(update={"by_button": True}),
            records=plan.records,
        )
    return plan


def _nothing_else(reading: Reading) -> bool:
    """Nothing is read beside the control but, at most, a "no" ("no, forget it")."""
    answer = reading.answer
    return not (
        (answer is not None and answer.value != NO)
        or reading.requests
        or reading.changes
        or reading.missing
        or reading.asks
        or reading.wants
    )


def _consents(rin: RuleInput, reading: Reading) -> bool:
    """A yes or a no to a confirmation that gates a write is taken only when it is the
    whole message, nothing else is read in it (no request, change, missing detail, question
    of its own, or `wants`: a second, independent mark that it asks for something), and its
    confidence reaches the consent floor. A new request is
    never consent, and a side remark never declines."""
    answer = reading.answer
    return (
        answer is not None
        and answer.whole_message
        and answer.confidence >= rin.thresholds.consent
        and not (
            reading.requests or reading.changes or reading.missing or reading.asks or reading.wants
        )
    )


def _unsupported(rin: RuleInput, reading: Reading) -> str | None:
    """Why the reading's answer is not an answer the message gives, or None.

    A message that asks a question of its own gives no free value (the model copied the
    question as the value) and no answer that claims the whole message. An answer given
    beside other words must show the words that give it, a part of the message and not all
    of it: its `quote` (an option or a yes/no; an option nobody chose is not taken), or the
    value itself, whose words no change or request detail of the same message claims (one
    phrase is not both the answer and a correction). Like `missing.choices`,
    this checks the model's evidence (`evidence.py`); it reads no meaning from the words."""
    answer = reading.answer
    if answer is None:
        return None
    if reading.asks and (answer.kind is AnswerKind.VALUE or answer.whole_message):
        return "answer.question"
    others = [r for r in reading.requests if not _about_active(rin, r)]
    if answer.kind is AnswerKind.VALUE and _claimed(answer.value, reading.changes, others):
        return "answer.claimed"
    if not answer.whole_message and (reading.changes or others):
        if _choice_beside(rin, reading, others):
            return None
        # Which words give a partial answer and which the request or the
        # correction beside it cannot be told apart, so it is asked again; the change is
        # applied and the request takes its own row.
        return "answer.beside"
    if answer.whole_message:
        return None
    if answer.kind is not AnswerKind.VALUE:
        return None if part_of(answer.quote, rin.text) else "answer.unquoted"
    if not part_of(answer.value, rin.text) or _claimed(answer.value, (), reading.requests):
        return "answer.unquoted"
    return None


def _choice_beside(rin: RuleInput, reading: Reading, others: Sequence[Request]) -> bool:
    """The answer picks an option (not a yes or a no) by words quoted from the message,
    nothing is corrected, and no other request claims words of its own (no details, and no
    quoted timing or other-target words), so the quoted words are the answer's
    alone. `_fits` has already checked the option is one the menu offers now."""
    answer = reading.answer
    return (
        answer is not None
        and answer.kind is AnswerKind.CHOICE
        and not reading.changes
        and not any(r.details for r in others)
        and part_of(answer.quote, rin.text)
        and not _request_quoted(answer.quote or "", others)
    )


def _request_quoted(quote: str, requests: Sequence[Request]) -> bool:
    """A word of `quote` is one a request quotes as its own evidence (`when_quote`,
    `another.quote`): one phrase is not both the answer and the request's timing or target."""
    said = [
        q
        for r in requests
        for q in (r.when_quote, r.another.quote if r.another is not None else None)
        if q
    ]
    return bool({w for q in said for w in words(q)} & set(words(quote)))


def _about_active(rin: RuleInput, request: Request) -> bool:
    """The request is about the objective whose question is pending."""
    active = rin.active
    if active is None or _apart_from(request, active.objective):
        return False
    return request.refers_to == active.objective.id.hex or (
        request.refers_to is None and request.intent == active.objective.intent
    )


def _claimed(value: str, changes: Sequence[Change], requests: Sequence[Request]) -> bool:
    """A word of `value` is also a value the message's changes or these requests' details
    set: those words correct or ask for another objective, so they are not this answer."""
    claimed = {
        word
        for said in (
            *(v for change in changes for v in change.set.values()),
            *(v for request in requests for v in request.details.values()),
        )
        for word in words(said)
    }
    return bool(claimed & set(words(value)))


def _fits(answer: Answer, question: NeedInput) -> bool:
    """The answer is of the kind the question takes. A question that is not a
    confirmation but whose options are exactly its yes and its no (the engine's keep-or-change
    offer) is a yes/no question: a confirmation reading answers it as the option of the same
    id, as its tap would (a button is a message). Option ids only; a confirmation node, and
    consent, keep their own rules."""
    if question.node_type == CONFIRM:
        return answer.kind is AnswerKind.CONFIRM and answer.value in {YES, NO}
    if question.options:
        ids = {o.id for o in question.options}
        if ids == {YES, NO} and answer.kind is AnswerKind.CONFIRM:
            return answer.value in ids
        if ids == {YES, NO} and answer.kind is AnswerKind.VALUE:
            # The value itself, typed at the offer to use the one given earlier.
            # The node always takes whitespace out of a typed value, so it is tried so too.
            pattern = question.slot.pattern if question.slot is not None else None
            unspaced = "".join(answer.value.split())
            return pattern is not None and (
                could_fit(pattern, answer.value) or could_fit(pattern, unspaced)
            )
        return answer.kind is AnswerKind.CHOICE and answer.value in ids
    if question.node_type == COLLECT:
        return answer.kind is AnswerKind.VALUE and bool(answer.value.strip())
    return False


def _unfit(rin: RuleInput, answer: Answer, question: NeedInput) -> bool:
    """A whole-message free value for a workflow question that takes free text and whose
    slot declares a pattern, when no part of the message could satisfy that pattern
    (`answer_fit.could_fit`), is not an answer: it is not delivered, so no attempt of the
    workflow is used. Only what the workflow declares is read (its pattern), never what the
    slot is. Only language is held back: a message with no plain word in it
    (`answer_fit.reads_as_words`), such as digits of the wrong length, is an attempt at the
    value, and the workflow's own validation answers it. Loop safety: after
    `max_unfit_answers` such re-asks in a row it is delivered, and the workflow's own
    attempts and handoff take over. A value that might fit (a wrong one included), a
    question with options, and a slot with no pattern are unchanged."""
    slot = question.slot
    if (
        answer.kind is not AnswerKind.VALUE
        or not answer.whole_message
        or question.node_type != COLLECT
        or question.options
        or slot is None
        or not slot.pattern
        or rin.unfit_answers >= rin.thresholds.max_unfit_answers
    ):
        return False
    message = rin.text if rin.text is not None else answer.value
    return reads_as_words(message) and not could_fit(slot.pattern, message)


def _answer_asking(rin: RuleInput, *, accept: bool, rule: str, decisive: bool = True) -> Plan:
    """`decisive`: the decline is the whole message (a tap, or a typed whole-message "no"
    with nothing else read, above the consent floor); only then does it end a run."""
    asking = rin.asking
    if asking is None:
        return Plan(rule="form.stale_button", action=Reask(stale=True))
    if not accept:
        if asking.kind is AskingKind.NEXT_UP and asking.run is not None:
            if not decisive:
                return Plan(rule="answer.not_whole", action=Reask())
            # Declining a paused objective ends its run: through
            # the runtime's cancel, so the objective's status follows its run.
            return Plan(
                rule=rule, action=Cancel(traversal_id=asking.run, objective=asking.objective)
            )
        if asking.kind is AskingKind.NEXT_UP:
            return Plan(
                rule=rule,
                action=Reask(),
                records=(DropObjective(objective=asking.objective),),
            )
        return Plan(rule=rule, action=Reask())
    other_active = rin.active is not None and rin.active.objective.id != asking.objective
    switch = asking.now or not other_active
    if not switch:
        return Plan(
            rule=rule,
            action=Reask(noted=True),
            records=(EnqueueObjective(objective=asking.objective),),
        )
    if asking.run is not None:
        return Plan(rule=rule, action=Resume(traversal_id=asking.run))
    return Plan(
        rule=rule,
        action=StartObjective(
            objective=asking.objective, intent=asking.intent or "", now=other_active
        ),
    )


def _wait_turn(rin: RuleInput, requests: Sequence[Request]) -> Plan | None:
    """A request about the active objective while its run waits goes to the wait."""
    active = rin.active
    if active is None or active.question is not None or rin.asking is not None:
        return None
    for request in requests:
        if request.confidence < rin.thresholds.route:
            continue
        if request.refers_to == active.objective.id.hex or (
            request.refers_to is None and request.intent == active.objective.intent
        ):
            return Plan(
                rule="wait_turn", action=Deliver(traversal_id=active.traversal_id, text=rin.text)
            )
    return None


def _changes(rin: RuleInput, reading: Reading) -> tuple[Record, ...]:
    records: list[Record] = []
    for change in reading.changes:
        objective = _find(rin.objectives, _uuid(change.objective))
        if objective is None:
            continue
        values = _accepted(rin, objective.intent, change.set)
        if values:
            records.append(UpdateDetails(objective=objective.id, values=values))
    return tuple(records)


def _requests(
    rin: RuleInput,
    requests: Sequence[Request],
    missing: Sequence[Missing],
    *,
    records: tuple[Record, ...] = (),
    rule_prefix: str | None = None,
    wants: bool = False,
) -> Plan | None:
    """Request rules for the confident requests, in the customer's order: the first decides the
    action; later new intents are recorded and queued after it (several in one message)."""
    confident = [r for r in requests if r.confidence >= rin.thresholds.route]
    if not confident:
        return None
    for position, request in enumerate(confident):
        plan = _request(rin, request, missing, rule_prefix)
        if plan is not None:
            also = _also(rin, confident[position + 1 :])
            return Plan(rule=plan.rule, action=plan.action, records=records + plan.records + also)
    if rule_prefix is None and not any(r.intent == NO_INTENT for r in confident):
        # An intent id the reading's catalog does not list is treated as absent: the message is
        # unclear, never "we cannot help"; only an explicit "other" is. A tapped button the rules do
        # not offer keeps the unsupported path.
        return None
    if not wants and any(m.for_ not in rin.intents for m in missing):
        # The customer has not said what they want; asking what they need is not "we
        # cannot help". A confident request the reading also marks `wants` (asks for
        # something to be done) is a clear request no intent serves, whatever
        # `missing` says: two independent fields agree that it was asked for.
        return None
    return Plan(rule="no_intent", action=CannotHelp(again=_menu_again(rin)), records=records)


def _also(rin: RuleInput, requests: Sequence[Request]) -> tuple[Record, ...]:
    """The other new requests of a message, recorded and queued after what it decided."""
    active_intent = rin.active.objective.intent if rin.active is not None else None
    out: list[Record] = []
    for request in requests:
        entry = rin.intents.get(request.intent)
        if (
            entry is None
            or request.confidence < rin.thresholds.route
            or request.refers_to is not None
            or (entry.intent in rin.repeats and request.another is None)
            or (entry.intent == active_intent and request.another is None)
            or any(isinstance(r, RecordObjective) and r.intent == entry.intent for r in out)
        ):
            continue
        out.append(
            RecordObjective(
                intent=entry.intent, details=_accepted(rin, entry.intent, request.details)
            )
        )
    return tuple(out)


def _request(
    rin: RuleInput, request: Request, missing: Sequence[Missing], rule_prefix: str | None
) -> Plan | None:
    """One request, or None when no catalog intent serves it."""
    active = rin.active
    now = request.when in (When.NOW, When.INSTEAD) and rule_prefix is None
    busy = active is not None

    def rule(name: str) -> str:
        return rule_prefix or name

    referred = _find(rin.objectives, _uuid(request.refers_to))
    if referred is not None and not _same_account(referred, rin.customer_ref):
        referred = None
    intent = request.intent
    if referred is not None and intent in rin.intents and intent != referred.intent:
        # Another intent about an earlier objective is a new request (its start reads
        # that objective's run), not a repeat or a continuation of it.
        referred = None
    if referred is not None and _finished(rin.objectives, referred):
        # Asking again for what was finished in this chat is an
        # ordinary new request of its intent, never confirmed first.
        intent = intent if intent in rin.intents else (referred.intent or "")
        referred = None
    if referred is not None:
        return _referred(rin, referred, intent=intent, now=now, rule=rule)
    entry = rin.intents.get(intent)
    if entry is None:
        return None
    if active is not None and continues(active.objective, entry.intent, rin.customer_ref):
        # The same thing again; also where "another one" does not apply to a request for another
        # thing of the active objective's intent (a confirmation that gates a write, the
        # conversation's question).
        return _again(rin, active, now=now, rule=rule)
    # A request verified as being for a different thing is never a repeat of an open one.
    repeat = None if request.another is not None else rin.repeats.get(entry.intent)
    if repeat is not None and (
        _not_started(rin.objectives, repeat.objective) or _in_lane(rin.objectives, repeat.objective)
    ):
        # An objective already on the agenda but never started is not a repeat of
        # something in progress: "now" starts it (pausing the active one), "after" notes
        # that it is already on the list.
        return _referred(rin, repeat.objective, intent=entry.intent, now=now, rule=rule)
    if repeat is not None:
        return Plan(
            rule=rule("request.repeat"),
            action=ConfirmRepeat(
                objective=repeat.objective.id,
                intent=entry.intent,
                run=repeat.objective.live_run,
                now=now,
            ),
        )
    # `missing` for a chosen intent never blocks its start;
    # the workflow asks for what it accepts or collects itself.
    details = _accepted(rin, entry.intent, request.details)
    if not busy:
        return Plan(rule=rule("request.start"), action=Start(intent=entry.intent, details=details))
    if now:
        return Plan(
            rule=rule("request.now"), action=PauseAndStart(intent=entry.intent, details=details)
        )
    return Plan(
        rule=rule("request.after"),
        action=Reask(noted=True),
        records=(RecordObjective(intent=entry.intent, details=details),),
    )


def _again(rin: RuleInput, active: ActiveRun, *, now: bool, rule: Callable[[str], str]) -> Plan:
    """The active objective's intent asked for again while its run asks a question; its
    question is never answered by it. A question about it (the reading's `question`) shows
    its question again. Typed or tapped, with no question of the conversation's own pending,
    it is already going on, so asking "shall we continue it?" would be pointless: we say we
    are on it and ask its question again (nothing is delivered, so no attempt of the workflow
    is used, as for a restated value); a tap keeps its form rule id. Only while the conversation's
    own question is pending (a re-ask would show that one) is it confirmed first as a repeat of an
    open objective.
    """
    if active.question is None or _asks(rin):
        return Plan(rule=rule("request.continue"), action=Resume(traversal_id=active.traversal_id))
    if rin.asking is None:
        return Plan(rule=rule(RESTATED_REQUEST_RULE), action=Reask(on_it=True))
    return Plan(
        rule=rule("request.repeat"),
        action=ConfirmRepeat(
            objective=active.objective.id,
            intent=active.objective.intent or "",
            run=active.traversal_id,
            now=now,
        ),
    )


def _asks(rin: RuleInput) -> bool:
    return isinstance(rin.read, Read) and rin.read.reading.asks


def _referred(
    rin: RuleInput,
    objective: Objective,
    *,
    intent: str,
    now: bool,
    rule: Callable[[str], str],
) -> Plan:
    objectives = rin.objectives
    active = rin.active
    if active is not None and active.objective.id == objective.id:
        if intent == objective.intent:
            return _again(rin, active, now=now, rule=rule)
        return Plan(rule=rule("request.continue"), action=Resume(traversal_id=active.traversal_id))
    busy = active is not None
    intent = objective.intent or ""
    if _in_lane(objectives, objective) and objective.live_run is not None:
        # "now" brings it to the front (the active one is paused); otherwise
        # it is already on its way and comes forward when the active one ends.
        if busy and not now:
            return Plan(rule=rule("request.after"), action=Reask(already_noted=intent))
        return Plan(
            rule=rule("request.now" if busy else "request.continue"),
            action=Resume(traversal_id=objective.live_run),
        )
    if objective in objectives.paused and objective.live_run is not None:
        if busy and not now:
            return Plan(rule=rule("request.after"), action=Reask(noted=True))
        return Plan(rule=rule("request.continue"), action=Resume(traversal_id=objective.live_run))
    if objective in objectives.recent and objective.last_run_status is TraversalStatus.FAILED:
        if busy and not now:
            return Plan(
                rule=rule("request.retry"),
                action=Reask(noted=True),
                records=(EnqueueObjective(objective=objective.id),),
            )
        return Plan(
            rule=rule("request.retry"),
            action=Retry(objective=objective.id, intent=intent, now=busy),
        )
    # Queued, or paused with no run (its start failed): start it.
    if busy and not now:
        return Plan(rule=rule("request.after"), action=Reask(already_noted=intent))
    return Plan(
        rule=rule("request.now" if busy else "request.start"),
        action=StartObjective(objective=objective.id, intent=intent, now=busy),
    )


def _lane(rin: RuleInput, plan: Plan) -> Plan:
    """When the plan starts or keeps a front objective
    and records other new requests, the first of them starts in the background if the lane is
    free, whether it was asked for "also" or "after that"; the rest stay queued."""
    if rin.objectives.background is not None or not _keeps_front(rin, plan.action):
        return plan
    index = next((i for i, r in enumerate(plan.records) if isinstance(r, RecordObjective)), None)
    if index is None:
        return plan
    records = list(plan.records)
    records[index] = records[index].model_copy(update={"background": True})
    return plan.model_copy(update={"records": tuple(records)})


def _keeps_front(rin: RuleInput, action: object) -> bool:
    """The plan leaves an objective in front for the turn: it starts one, or the active one
    goes on (answered, asked again, moved back)."""
    match action:
        case Start() | PauseAndStart() | Replace() | Retry() | StartObjective() | Resume():
            return True
        case Cancel(then=then):
            return then is not None
        case Deliver() | Reask() | Jump() | Back():
            return rin.active is not None
        case _:
            return False


def _in_lane(objectives: ObjectiveSet, objective: Objective) -> bool:
    """The background objective: asked for again, it is already going on."""
    return objectives.background is not None and objectives.background.id == objective.id


def _finished(objectives: ObjectiveSet, objective: Objective) -> bool:
    """Off the agenda and not failed: its last run completed (a failed one is retried)."""
    failed = objective.last_run_status is TraversalStatus.FAILED
    return objective in objectives.recent and not failed


def _not_started(objectives: ObjectiveSet, objective: Objective) -> bool:
    """On the agenda with no run: queued, or paused after its start failed."""
    return objective.live_run is None and (
        objective in objectives.queued or objective in objectives.paused
    )


def _unclear(rin: RuleInput, requests: Sequence[Request], records: tuple[Record, ...]) -> Plan:
    """Never guess. Ask which topic (the open objectives and the likely intents); after
    `max_unclear_turns` unclear turns in a row, the menu (led by a line that says so)."""
    if rin.unclear_turns + 1 >= rin.thresholds.max_unclear_turns:
        return Plan(rule="unclear.menu", action=_unclear_menu(rin), records=records)
    candidates = tuple(
        dict.fromkeys(
            r.intent
            for r in requests
            if r.confidence >= rin.thresholds.clarify and r.intent in rin.intents
        )
    )
    objectives = rin.objectives
    open_ids = tuple(
        o.id
        for o in (
            *((objectives.active,) if objectives.active is not None else ()),
            *objectives.paused,
        )
    )
    if not candidates and not open_ids:
        return Plan(rule="unclear.menu", action=_unclear_menu(rin), records=records)
    return Plan(
        rule="unclear", action=Clarify(objectives=open_ids, intents=candidates), records=records
    )


def _unclear_menu(rin: RuleInput) -> Menu:
    """The menu for an unclear message is never the same reply twice in a row. Right
    after an objective was completed, with nothing open, it asks whether there is anything
    else; otherwise it says the message was not understood, with another line (and, when the
    active run's root graph allows it, the offer of a person) when the previous reply was
    already a menu."""
    objectives = rin.objectives
    just_done = (
        rin.menu_turns == 0
        and rin.unclear_turns == 0
        and rin.active is None
        and rin.asking is None
        and not objectives.paused
        and any(o.last_run_status is TraversalStatus.COMPLETED for o in objectives.recent)
    )
    if just_done:
        return Menu(lead=MenuLead.ANYTHING_ELSE)
    if not _menu_again(rin):
        return Menu(lead=MenuLead.UNCLEAR)
    person = rin.active is not None and rin.active.allows_human_request
    return Menu(lead=MenuLead.UNCLEAR_AGAIN, person=person)


def _menu_again(rin: RuleInput) -> bool:
    """The previous reply showed the menu with the first lead-in: this one takes the other
    (they alternate, so two replies in a row never match)."""
    return rin.menu_turns % 2 == 1


# --- helpers ------------------------------------------------------------------------------


def _same_account(objective: Objective, customer_ref: str | None) -> bool:
    """Not another confirmed account's objective: with no account confirmed,
    the conversation's own objectives stay reachable."""
    return customer_ref is None or objective.customer_ref in (None, customer_ref)


def continues(objective: Objective, intent: str, customer_ref: str | None) -> bool:
    """A request for `intent` continues `objective`: the same intent, and not another
    account's objective."""
    return objective.intent == intent and _same_account(objective, customer_ref)


def _set_aside(objectives: ObjectiveSet) -> tuple[Objective, ...]:
    """Objectives on the agenda other than the active one: paused, in the background lane and
    queued."""
    background = (objectives.background,) if objectives.background is not None else ()
    return (*objectives.paused, *background, *objectives.queued)


def _find(objectives: ObjectiveSet, objective: UUID | None) -> Objective | None:
    if objective is None:
        return None
    every = (
        *((objectives.active,) if objectives.active is not None else ()),
        *_set_aside(objectives),
        *objectives.recent,
    )
    return next((o for o in every if o.id == objective), None)


def _uuid(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _accepted(rin: RuleInput, intent: str | None, values: Mapping[str, str]) -> dict[str, str]:
    """Details keyed only by the names the intent accepts, and said in this
    message: a value the model took from an older turn is not this message's."""
    entry = rin.intents.get(intent) if intent is not None else None
    accepts = set(entry.accepts) if entry is not None else set()
    return {k: v for k, v in values.items() if k in accepts and said_in(v, rin.text)}
