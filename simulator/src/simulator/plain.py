"""A scenario failure in plain words, for the builder's check report (audit E-46).

`script[1]: status: expected AWAITING_INPUT, got none` becomes "Entry 2 (a check): the bot
should be waiting for the customer's answer, but no conversation was in progress." One
sentence per failure; the raw message stays in the report's `failures`.
"""

from collections.abc import Callable, Mapping
from json import dumps

from engine.application.builder.diagnosis import (
    ExpectationProse,
    edge_choice_name,
    field_name,
    name_prose_references,
    node_name,
    tool_name,
)
from simulator.assertions import Mismatch
from simulator.probe import Missing
from simulator.results import Failure

STATUS_WORDS: Mapping[str, str] = {
    "RUNNING": "still working",
    "AWAITING_INPUT": "waiting for the customer's answer",
    "WAITING_EVENT": "waiting for an update from another system",
    "WAITING_TIMER": "waiting for a timer",
    "WAITING_HUMAN": "with a person (handed over)",
    "COMPLETED": "finished",
    "FAILED": "stopped with an error",
    "CANCELLED": "cancelled",
    "none": "not in a conversation",
}
ENTRY_WORDS: Mapping[str, str] = {
    "user": "a customer message",
    "contact": "a change of channel or conversation",
    "event": "an update from another system",
    "advance": "a jump in time",
    "fault": "a simulated system failure",
    "crash": "a simulated crash",
    "expect": "a check",
    "assert": "the final check",
}


def plain_failure(failure: Failure) -> str:
    """One sentence: where in the script, then what did not hold (or the world's refusal)."""
    where = _where(failure)
    if failure.checks:
        return f"{where}: {'; '.join(plain_check(check) for check in failure.checks)}."
    return f"{where}: {name_prose_references(failure.message)}"


def plain_check(check: Mismatch) -> str:
    name, detail = check_parts(check)
    describe = _BY_CHECK.get(name)
    if describe is None:
        check_name = name_prose_references(check.check)
        return f"{check_name} should be {check.expected}, but it was {check.actual}"
    if (
        name == "decisions"
        and check.actual == "no rule matched"
        and isinstance(check.actual_value, Missing)
    ):
        return f"the decision “{detail}” should match rule “{check.expected}”, but no rule matched"
    return describe(detail, check.expected, check.actual)


def check_parts(check: Mismatch) -> tuple[str, str]:
    name, _, detail = check.check.partition(".")
    if "." in check.check and name not in _BY_CHECK:
        # `<root>.status` etc. (an `expect` with `root:`): describe the inner check.
        inner, _, rest = detail.partition(".")
        name, detail = inner, rest
    return name, detail


def expectation_prose(check: Mismatch, names: Mapping[str, str]) -> ExpectationProse:
    kind, detail = check_parts(check)
    expected, actual = check.expected, check.actual
    missing = isinstance(check.actual_value, Missing)

    def node(value: str) -> str:
        return repr(node_name(value, names))

    def edge(value: str) -> str:
        return edge_choice_name(value, names)

    match kind:
        case "says" | "never_says":
            replies = ", ".join(map(repr, check.observed_items))
            if kind == "says":
                return ExpectationProse(
                    f"the workflow replied with {replies}"
                    if replies
                    else "the workflow sent no reply",
                    f"it to say {expected}",
                    f"make the workflow send a reply containing {expected}",
                    "expect text from the actual reply"
                    if replies
                    else "remove the requirement for a reply",
                    remove_check=not check.observed_items,
                )
            forbidden = expected.removeprefix("no ")
            return ExpectationProse(
                f"the workflow said {forbidden}",
                "it to leave that text out of its replies",
                f"remove {forbidden} from the reply",
                f"remove the rule forbidding {forbidden} in replies",
            )
        case "cursor":
            return ExpectationProse(
                "no conversation was active" if missing else f"the workflow was at {node(actual)}",
                f"the workflow to be at {node(expected)}",
                f"route the workflow to {node(expected)}",
                "remove the required stopping point"
                if missing
                else f"expect the workflow to be at {node(actual)}",
            )
        case "status":
            return ExpectationProse(
                "no conversation was active"
                if actual == "none"
                else f"the workflow was {_status(actual)}",
                f"the workflow to be {_status(expected)}",
                f"leave the workflow {_status(expected)}",
                "remove the required workflow state"
                if actual == "none"
                else f"expect the workflow to be {_status(actual)}",
            )
        case "last_edge":
            if expiry := check.prompt_expiry:
                destination = node(expiry.destination)
                return ExpectationProse(
                    f"the prompt expired and the workflow went to {destination}",
                    f"the workflow to take the {edge(expected)} exit",
                    f"route the workflow through the {edge(expected)} exit",
                    f"check that the workflow visits {destination} after expiry instead",
                )
            return ExpectationProse(
                "the workflow has not resumed from a pause"
                if missing
                else f"the workflow took the {edge(actual)} exit",
                f"the workflow to take the {edge(expected)} exit",
                f"route the workflow through the {edge(expected)} exit",
                "remove the required resume exit" if missing else f"expect the {edge(actual)} exit",
            )
        case "ctx":
            field = f"the saved value {field_name(detail)!r}"
            wanted = _value(check.expected_value, expected)
            found = _value(check.actual_value, actual)
            return ExpectationProse(
                f"{field} was {'not set' if missing else found}",
                f"it to be {wanted}",
                f"set {field} to {wanted}",
                f"remove the requirement for {field}"
                if missing
                else f"expect {field} to be {found}",
            )
        case "binding":
            wanted = _binding_words(expected)
            found = _binding_words(actual)
            return ExpectationProse(
                "the workflow did not interpret the message"
                if actual == "none"
                else f"the workflow interpreted the message as {found}",
                f"the message to be interpreted as {wanted}",
                f"make the workflow interpret the message as {wanted}",
                "change the message or the expected interpretation",
            )
        case "outcome" | "outcomes":
            subject = f"the {detail!r} workflow" if detail else "the workflow"
            return ExpectationProse(
                f"{subject} recorded no outcome"
                if missing
                else f"{subject} ended with outcome {actual!r}",
                f"it to end with {expected!r}",
                f"set the outcome to {expected!r}",
                "remove the required outcome" if missing else f"expect outcome {actual!r}",
            )
        case "visited":
            visited = ", ".join(map(node, check.observed_items))
            wanted = ", ".join(map(node, check.expected_items))
            return ExpectationProse(
                f"the workflow visited {visited}" if visited else "the workflow visited no nodes",
                f"it to visit {wanted} in that order",
                f"route the workflow through {wanted} in that order",
                "update the required node order to match the route taken",
            )
        case "visit_count" | "tool_calls" | "created":
            if kind == "created":
                return ExpectationProse(
                    f"the workflow created {_records(actual, detail)}",
                    f"it to create {_records(expected, detail)}",
                    f"make the workflow create {_records(expected, detail)}",
                    f"expect the workflow to create {_records(actual, detail)}",
                )
            verb, item = {
                "visit_count": ("visit", node(detail)),
                "tool_calls": ("call", repr(tool_name(detail))),
            }[kind]
            past = "visited" if verb == "visit" else "called"
            requirement = f"{verb} {item} {_times(expected)}"
            return ExpectationProse(
                f"the workflow {past} {item} {_times(actual)}",
                f"it to {requirement}",
                f"make the workflow {requirement}",
                f"expect the workflow to {verb} {item} {_times(actual)}",
            )
        case "decisions":
            policy = f"the {detail!r} decision"
            if missing:
                observed = (
                    f"no rule matched in {policy}"
                    if actual == "no rule matched"
                    else f"{policy} did not run"
                )
            else:
                observed = f"{policy} matched rule {actual!r}"
            return ExpectationProse(
                observed,
                f"it to match {expected!r}",
                f"make {policy} match rule {expected!r}",
                f"remove the requirement for {policy}"
                if missing
                else f"expect rule {actual!r} for {policy}",
            )
        case _:
            return ExpectationProse(
                f"the result for {check.check!r} was {actual}",
                expected,
                f"make the result for {check.check!r} match {expected}",
                f"review the expected result for {check.check!r}",
            )


def _value(value: object, display: str) -> str:
    if isinstance(value, Missing):
        return display
    return repr(value) if isinstance(value, str) else dumps(value, ensure_ascii=False)


def _times(count: str) -> str:
    return "once" if count == "1" else "twice" if count == "2" else f"{count} times"


def _records(count: str, kind: str) -> str:
    noun = "record" if count == "1" else "records"
    return f"{count} {noun} of type {kind!r}"


def _binding_words(value: str) -> str:
    act, _, target = value.partition(" → ")
    label = act.lower().replace("_", " ")
    return f"{label!r} for {node_name(target, {})!r}" if target else repr(label)


def _where(failure: Failure) -> str:
    kind = ENTRY_WORDS.get(failure.entry_kind or "", "the start")
    if failure.entry_index is None:
        return "At the final check" if failure.entry_kind == "assert" else f"At {kind}"
    return f"Entry {failure.entry_index + 1} ({kind})"


def _status(word: str) -> str:
    return STATUS_WORDS.get(word, word.lower())


type _Describe = Callable[[str, str, str], str]

_BY_CHECK: Mapping[str, _Describe] = {
    "cursor": lambda _, expected, actual: (
        f"the conversation should be at “{expected}”, but it was at “{actual}”"
    ),
    "status": lambda _, expected, actual: (
        f"the bot should be {_status(expected)}, but it was {_status(actual)}"
    ),
    "last_edge": lambda _, expected, actual: (
        f"the conversation should have gone on by “{expected}”, but went on by “{actual}”"
    ),
    "says": lambda _, expected, actual: (
        f"the bot should say {expected}, but it sent no reply"
        if actual == "no reply"
        else f"the bot should say {expected}, but it said {actual.removeprefix('replies ')}"
    ),
    "never_says": lambda _, expected, actual: (
        f"the bot should say {expected.removeprefix('no ')} at no point, but it said "
        f"{actual.removeprefix('replies ')}"
    ),
    "ctx": lambda path, expected, actual: (
        f"the saved value “{field_name(path)}” should be {expected}, but it was {actual}"
    ),
    "binding": lambda _, expected, actual: (
        f"the message should be understood as {expected}, but it was understood as {actual}"
    ),
    "outcome": lambda _, expected, actual: (
        f"the conversation should end with “{expected}”, but it ended with “{actual}”"
    ),
    "outcomes": lambda root, expected, actual: (
        f"“{root}” should end with “{expected}”, but it ended with “{actual}”"
    ),
    "visited": lambda _, expected, actual: (
        f"the conversation should pass through {expected}, but it took {actual}"
    ),
    "visit_count": lambda node, expected, actual: (
        f"“{node}” should be visited {expected} time(s), but it was visited {actual}"
    ),
    "tool_calls": lambda tool, expected, actual: (
        f"“{tool_name(tool)}” should be called {expected} time(s), but it was called {actual}"
    ),
    "decisions": lambda policy, expected, actual: (
        f"the decision “{policy}” should match rule “{expected}”, but it matched “{actual}”"
    ),
    "created": lambda kind, expected, actual: (
        f"{expected} {kind} should be created, but {actual} were"
    ),
}
