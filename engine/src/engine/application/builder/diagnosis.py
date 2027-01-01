"""Structured, author-facing reasons for a non-passing scenario or finding."""

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef


class DiagnosisCategory(StrEnum):
    EXPECTATION_MISMATCH = "EXPECTATION_MISMATCH"
    ROUTE_DIVERGED = "ROUTE_DIVERGED"
    ROUTE_STOPPED = "ROUTE_STOPPED"
    ACTION_REFUSED = "ACTION_REFUSED"
    UNHANDLED_TOOL_ERROR = "UNHANDLED_TOOL_ERROR"
    WAIT_NEVER_ENDS = "WAIT_NEVER_ENDS"
    LOOP_LIMIT = "LOOP_LIMIT"
    DUPLICATE_WRITE = "DUPLICATE_WRITE"
    NO_OUTCOME = "NO_OUTCOME"
    UNEXPECTED_END = "UNEXPECTED_END"
    HARNESS_ERROR = "HARNESS_ERROR"
    DATA_UNSATISFIABLE = "DATA_UNSATISFIABLE"
    DATA_CHANGES_MID_RUN = "DATA_CHANGES_MID_RUN"
    NO_DRIVER = "NO_DRIVER"
    CONTRADICTORY_CONDITIONS = "CONTRADICTORY_CONDITIONS"
    NEEDS_MODEL = "NEEDS_MODEL"
    STALE_TEST = "STALE_TEST"
    INVALID_TEST_DATA = "INVALID_TEST_DATA"


class Blame(StrEnum):
    WORKFLOW = "WORKFLOW"
    TEST = "TEST"
    TEST_DATA = "TEST_DATA"
    ENVIRONMENT = "ENVIRONMENT"
    ENGINE = "ENGINE"


class DiagnosisOutcome(StrEnum):
    FAILED = "FAILED"
    ERROR = "ERROR"
    UNDRIVABLE = "UNDRIVABLE"
    SKIPPED = "SKIPPED"
    FINDING = "FINDING"


class FixAction(StrEnum):
    EDIT_WORKFLOW = "EDIT_WORKFLOW"
    EDIT_TEST = "EDIT_TEST"
    UPDATE_EXPECTATION = "UPDATE_EXPECTATION"
    EDIT_TEST_DATA = "EDIT_TEST_DATA"
    CREATE_TEST_DATA = "CREATE_TEST_DATA"
    CONFIGURE = "CONFIGURE"
    RERUN = "RERUN"
    REPORT_BUG = "REPORT_BUG"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class DiagnosisLocation(_Model):
    file: str
    line: int


class DiagnosisStep(_Model):
    index: int | None = None
    entry_kind: str | None = None
    node: str | None = None
    node_label: str | None = None
    expected_edge: str | None = None
    taken_edge: str | None = None
    location: DiagnosisLocation | None = None


class DiagnosisRoute(_Model):
    planned: tuple[str, ...]
    taken: tuple[str, ...]
    diverged_at: int | None


class DiagnosisCheck(_Model):
    check: str
    expected: str
    actual: str


class DiagnosisEvidence(_Model):
    checks: tuple[DiagnosisCheck, ...] = ()
    transcript_tail: tuple[str, ...] = Field(default=(), max_length=8)
    tool: str | None = None
    tool_error: str | None = None
    detail: str | None = None


class FixTarget(_Model):
    node: str | None = None
    edge: str | None = None
    entry_index: int | None = None
    check: str | None = None
    fixture: str | None = None
    setting: str | None = None
    suggested_value: JsonValue = None
    remove_check: bool = False

    @model_serializer(mode="wrap")
    def _serialize(self, serialize: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        result: dict[str, JsonValue] = serialize(self)
        if "suggested_value" not in self.model_fields_set:
            result.pop("suggested_value", None)
        if not self.remove_check:
            result.pop("remove_check", None)
        return result


class Fix(_Model):
    action: FixAction
    title: str = Field(max_length=70)
    detail: str
    target: FixTarget = Field(default_factory=FixTarget)


class Diagnosis(_Model):
    outcome: DiagnosisOutcome
    category: DiagnosisCategory
    blame: Blame
    headline: str = Field(max_length=120)
    why: str
    step: DiagnosisStep | None
    route: DiagnosisRoute | None
    evidence: DiagnosisEvidence
    fixes: tuple[Fix, ...] = Field(min_length=1)


class DiagnosisSummary(_Model):
    by_blame: dict[Blame, int]
    by_category: dict[DiagnosisCategory, int]
    total: int


def summarize(diagnoses: Sequence[Diagnosis]) -> DiagnosisSummary:
    return DiagnosisSummary(
        by_blame=dict(Counter(item.blame for item in diagnoses)),
        by_category=dict(Counter(item.category for item in diagnoses)),
        total=len(diagnoses),
    )


type Profile = tuple[DiagnosisOutcome, Blame, str, FixAction, str, str]
C, Outcome, B, A = DiagnosisCategory, DiagnosisOutcome, Blame, FixAction
_PROFILES: dict[DiagnosisCategory, Profile] = {
    C.EXPECTATION_MISMATCH: (
        Outcome.FAILED,
        B.WORKFLOW,
        "The result did not match the test expectation.",
        A.EDIT_WORKFLOW,
        "Check the workflow result",
        "Correct the workflow if the expected result is right.",
    ),
    C.ROUTE_DIVERGED: (
        Outcome.FAILED,
        B.TEST_DATA,
        "The workflow took a different route.",
        A.EDIT_TEST_DATA,
        "Adjust the test data",
        "Set the test data so the expected branch condition holds.",
    ),
    C.ROUTE_STOPPED: (
        Outcome.FAILED,
        B.WORKFLOW,
        "The workflow stopped before the planned route ended.",
        A.EDIT_WORKFLOW,
        "Add an exit or timeout",
        "Check whether this node can reach the next planned edge.",
    ),
    C.ACTION_REFUSED: (
        Outcome.FAILED,
        B.TEST,
        "The test action could not be applied.",
        A.EDIT_TEST,
        "Correct the test action",
        "Use an action the workflow accepts at this point.",
    ),
    C.UNHANDLED_TOOL_ERROR: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow did not handle a tool error.",
        A.EDIT_WORKFLOW,
        "Handle the tool error",
        "Add an error exit for the failed tool.",
    ),
    C.WAIT_NEVER_ENDS: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow was still waiting when the test ended.",
        A.EDIT_WORKFLOW,
        "Add a timeout or exit",
        "Give the wait a way to end without the awaited input.",
    ),
    C.LOOP_LIMIT: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow exceeded its visit limit.",
        A.EDIT_WORKFLOW,
        "Bound the loop",
        "Add a limit or a reachable exit from the loop.",
    ),
    C.DUPLICATE_WRITE: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow called a write tool more than once.",
        A.EDIT_WORKFLOW,
        "Guard against repeated writes",
        "Skip the repeated write or use an idempotency key.",
    ),
    C.NO_OUTCOME: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow did not produce an outcome.",
        A.EDIT_WORKFLOW,
        "Set an outcome",
        "Set the outcome at the end of this route.",
    ),
    C.UNEXPECTED_END: (
        Outcome.FINDING,
        B.WORKFLOW,
        "The workflow ended unexpectedly.",
        A.EDIT_WORKFLOW,
        "Check the route exit",
        "Set an outcome or connect the intended next edge.",
    ),
    C.HARNESS_ERROR: (
        Outcome.ERROR,
        B.ENGINE,
        "The test harness could not finish the run.",
        A.RERUN,
        "Rerun the test",
        "Run the test again. If it fails the same way, report the diagnostic detail.",
    ),
    C.DATA_UNSATISFIABLE: (
        Outcome.UNDRIVABLE,
        B.TEST_DATA,
        "No test data meets this route's conditions.",
        A.CREATE_TEST_DATA,
        "Create matching test data",
        "Provide a fixture that satisfies the route condition.",
    ),
    C.DATA_CHANGES_MID_RUN: (
        Outcome.UNDRIVABLE,
        B.TEST_DATA,
        "This route needs test data to change mid-run.",
        A.CREATE_TEST_DATA,
        "Split the test",
        "Use separate fixtures and tests for each state; mid-run fixture swaps are not supported.",
    ),
    C.NO_DRIVER: (
        Outcome.UNDRIVABLE,
        B.TEST,
        "The test generator cannot drive this route.",
        A.EDIT_TEST,
        "Write the test action by hand",
        "Add a script action that drives this edge.",
    ),
    C.CONTRADICTORY_CONDITIONS: (
        Outcome.UNDRIVABLE,
        B.WORKFLOW,
        "The route has contradictory conditions.",
        A.EDIT_WORKFLOW,
        "Review the conflicting conditions",
        "Make the conditions compatible or leave this unreachable route out of the suite.",
    ),
    C.NEEDS_MODEL: (
        Outcome.SKIPPED,
        B.ENVIRONMENT,
        "This test needs a model.",
        A.CONFIGURE,
        "Configure the model",
        "Set GOOGLE_API_KEY for runs that require a model.",
    ),
    C.STALE_TEST: (
        Outcome.SKIPPED,
        B.TEST,
        "The workflow changed since this test was generated.",
        A.RERUN,
        "Regenerate the test",
        "Generate a test from the current draft.",
    ),
    C.INVALID_TEST_DATA: (
        Outcome.FAILED,
        B.TEST_DATA,
        "The test data was refused before the workflow started.",
        A.EDIT_TEST_DATA,
        "Correct the test fixture",
        "Fix the fixture and run the test again.",
    ),
}


def node_name(node: str, names: Mapping[str, str]) -> str:
    name = names.get(node)
    if name:
        return name
    label = re.sub(r"[_-]+", " ", node.rsplit("/", 1)[-1])
    return label[:1].upper() + label[1:]


def tool_name(operation: str) -> str:
    return node_name(operation.rsplit(".", 1)[-1], {})


def field_name(path: str) -> str:
    return re.sub(r"[._-]+", " ", path.removeprefix("ctx."))


_CONTEXT_PATH = r"ctx\.[\w]+(?:\.[\w]+|\[\d+\])*"
_PROSE_LITERAL = r"""(?P<literal>(?<!\w)(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'))"""
_PROSE_REFERENCE = re.compile(
    rf"{_PROSE_LITERAL}|\b(?:count\((?P<count>{_CONTEXT_PATH})\)|size\((?P<size>{_CONTEXT_PATH})\)"
    rf"|(?P<field>{_CONTEXT_PATH})|(?P<tool>\w+(?:\.\w+)*\.\w+_\w+)\b)"
)
_PROSE_SPACING = re.compile(rf"{_PROSE_LITERAL}|\s+")


def name_prose_references(text: str) -> str:
    def label(match: re.Match[str]) -> str:
        if match["literal"] is not None:
            return match[0]
        if path := match["count"] or match["size"]:
            return f"the number of {field_name(path)}"
        if path := match["field"]:
            return field_name(path)
        return tool_name(match["tool"])

    return _PROSE_REFERENCE.sub(label, text)


def edge_name(edge: str, names: Mapping[str, str]) -> str:
    _, _, destination = edge.partition("->")
    target, _, label = destination.rpartition(":")
    if not target or not label:
        return "the route exit"
    return f"'{node_name(target, names)}' ({node_name(label.replace('.', ' '), {})})"


def edge_choice_name(value: str, names: Mapping[str, str]) -> str:
    return edge_name(value, names) if "->" in value else f"'{node_name(value, {})}'"


def graph_node_names(
    root: CompiledGraph, resolve: Callable[[GraphRef], CompiledGraph | None]
) -> dict[str, str]:
    names: dict[str, str] = {}

    def visit(graph: CompiledGraph, prefix: str, parents: frozenset[GraphRef]) -> None:
        if graph.ref in parents:
            return
        names.update(
            (f"{prefix}{node.id}", node.spec.title or node_name(node.id, {}))
            for node in graph.nodes.values()
        )
        for ref in sorted(graph.subgraph_refs()):
            if child := resolve(ref):
                visit(child, f"{prefix}{ref.id}/", parents | {graph.ref})

    visit(root, "", frozenset())
    return names


def name_references(
    text: str, names: Mapping[str, str], *, edges: Sequence[str] = (), nodes: Sequence[str] = ()
) -> str:
    replacements = {
        edge: f"'{node_name(edge.partition('->')[0], names)}' to {edge_name(edge, names)}"
        for edge in edges
    }
    replacements.update((node, f"'{node_name(node, names)}'") for node in nodes if node)
    keys = sorted((key for key in replacements if key and key in text), key=len, reverse=True)
    if not keys:
        return text
    pattern = "|".join(map(re.escape, keys))
    return re.sub(
        rf"(?<![\w/.-])(?:{pattern})(?![\w/-]|\.[\w])",
        lambda match: replacements[match[0]],
        text,
    )


@dataclass(frozen=True, slots=True)
class ExpectationProse:
    observed: str
    expected: str
    workflow_fix: str
    test_fix: str
    remove_check: bool = False


def diagnose(
    category: DiagnosisCategory,
    *,
    why: str | None = None,
    headline: str | None = None,
    step: DiagnosisStep | None = None,
    route: DiagnosisRoute | None = None,
    evidence: DiagnosisEvidence | None = None,
    fixture: str | None = None,
    fixture_label: str | None = None,
    target_detail: str | None = None,
    expectation_value: JsonValue = None,
    has_expectation_value: bool = False,
    expectation_prose: ExpectationProse | None = None,
    subject: str | None = None,
    action_detail: str | None = None,
    names: Mapping[str, str] | None = None,
) -> Diagnosis:
    outcome, blame, title, action, fix_title, fix_detail = _PROFILES[category]
    target = FixTarget(
        node=step.node if step else None,
        edge=step.expected_edge if step else None,
        entry_index=step.index if step else None,
        fixture=fixture,
        check=target_detail
        if target_detail and re.fullmatch(_CONTEXT_PATH, target_detail)
        else None,
        setting="GOOGLE_API_KEY" if category is C.NEEDS_MODEL else None,
    )
    evidence = evidence or DiagnosisEvidence()
    tool = tool_name(evidence.tool) if evidence.tool else None
    check = evidence.checks[0] if evidence.checks else None
    names = names or {}
    label = (step.node_label or node_name(step.node, names)) if step and step.node else None
    if step and label and step.node_label is None:
        step = step.model_copy(update={"node_label": label})
    place = f"'{label}'" if label else None
    planned = edge_name(step.expected_edge, names) if step and step.expected_edge else None
    taken = edge_name(step.taken_edge, names) if step and step.taken_edge else None
    if check is not None and check.check == "last_edge":
        check = check.model_copy(
            update={
                "expected": edge_choice_name(check.expected, names),
                "actual": edge_choice_name(check.actual, names)
                if has_expectation_value or check.actual != "none"
                else "no exit",
            }
        )
    elif check is not None and check.check in {"cursor", "visited"}:
        ids = (step.node,) if step and step.node else ()
        edges = tuple(re.findall(r"[\w/-]+->[\w/-]+:[\w.-]+", f"{check.expected} {check.actual}"))
        check = check.model_copy(
            update={
                "expected": name_references(
                    check.expected, names, edges=edges, nodes=(*names, *ids)
                ),
                "actual": name_references(check.actual, names, edges=edges, nodes=(*names, *ids)),
            }
        )
    if category is C.EXPECTATION_MISMATCH and check is not None and expectation_prose:
        observed = expectation_prose.observed
        location = f"At {place}, " if place else ""
        headline = (
            f"{location}{observed if place else observed[:1].upper() + observed[1:]}, "
            f"but the test expected {expectation_prose.expected}"
        )
        fix_detail = f"If the test is right, {expectation_prose.workflow_fix}" + (
            f" at {place}." if place else "."
        )
        target = target.model_copy(update={"check": check.check})
    elif category is C.EXPECTATION_MISMATCH and check is not None:
        check_name = name_prose_references(check.check)
        headline = (
            f"{place or subject or 'Test'}: {check_name} was {check.actual}; "
            f"expected {check.expected}"
        )
        fix_detail = (
            f"Change {place or 'the workflow'} to produce {check.expected} for {check_name}, "
            "if the test expectation is correct."
        )
        target = target.model_copy(update={"check": check.check})
    elif category is C.ACTION_REFUSED and (action_detail or place or subject):
        action_name = action_detail or subject or "The scripted action"
        headline = f"{action_name} was refused" + (f" at {place}" if place else "")
        fix_detail = (
            f"Choose an action accepted at {place or 'scenario start'} instead of {action_name}."
        )
    elif category is C.ROUTE_DIVERGED and planned and taken:
        location = f"At {place}" if place else "At the branch"
        headline = f"{location} the workflow went to {taken} instead of {planned}"
        fixture_name = f"the fixture {fixture_label!r}" if fixture_label else "the test fixture"
        fix_detail = f"Make {fixture_name} satisfy the condition for {planned}."
        if target_detail:
            fix_detail = (
                f"Change {field_name(target_detail)} in {fixture_name} "
                f"so the workflow goes to {planned}."
            )
            target = target.model_copy(update={"check": target_detail})
    elif category is C.ROUTE_STOPPED and planned:
        headline = f"{place or 'The workflow'} stopped before reaching {planned}"
        fix_detail = f"Make {place or 'the stopping node'} reach {planned} or time out."
    elif category is C.UNEXPECTED_END and place and taken:
        headline = f"The route continued past {place} to {taken}"
        fix_detail = f"Set the intended terminal outcome at {place}, or regenerate the route."
    elif category is C.UNHANDLED_TOOL_ERROR and tool:
        headline = f"'{tool}' failed" + (f" at {place}" if place else "")
        error = f" ({evidence.tool_error})" if evidence.tool_error else ""
        why = f"'{tool}'{error} left {place or 'the tool node'} in FAILED without taking an exit."
        fix_detail = f"Add an error exit for '{tool}'{error} at {place or 'the tool node'}."
    elif category is C.WAIT_NEVER_ENDS and place:
        headline = f"{place} was still waiting"
        fix_detail = f"Give {place} a timeout edge or supply its awaited input in the test."
    elif category is C.LOOP_LIMIT and place:
        headline = f"{place} reached the workflow visit limit"
        fix_detail = f"Add a bound or a reachable exit to the cycle through {place}."
    elif category is C.DUPLICATE_WRITE and tool:
        headline = f"'{tool}' wrote more than once" + (f" at {place}" if place else "")
        fix_detail = (
            f"Guard '{tool}' at {place or 'the repeat call site'} or use an idempotency key."
        )
    elif category is C.NO_OUTCOME and place:
        headline = f"{place} ended without an outcome"
        fix_detail = f"Set an outcome at {place} for this route."
    elif category is C.HARNESS_ERROR and subject:
        headline = f"The harness stopped {subject}"
        fix_detail = f"Rerun {subject}; report the stack trace if the exception recurs."
    elif category is C.DATA_UNSATISFIABLE and (target_detail or planned or subject):
        condition = (
            target_detail
            or (f"{place} reaching {planned}" if place and planned else planned)
            or subject
        )
        if target_detail and re.fullmatch(_CONTEXT_PATH, target_detail):
            field = field_name(target_detail)
            location = f" at {place}" if place else ""
            headline = f"No fixture provides the required {field} value{location}"
            fix_detail = action_detail or f"Provide test data with the required {field} value."
            target = target.model_copy(update={"check": target_detail})
        else:
            headline = f"No fixture satisfies {condition}"
            fix_detail = action_detail or f"Provide test data that makes {condition} reachable."
    elif category is C.DATA_CHANGES_MID_RUN and place:
        headline = f"{place} needs different fixture data mid-run"
        fix_detail = f"Split the run at {place} and give each test a separate fixture."
    elif category is C.NO_DRIVER and (planned or subject):
        headline = f"No scripted driver for {planned or subject}"
        if place and planned:
            headline += f" from {place}"
        fix_detail = f"Add a script action or setup input for {planned or subject}."
    elif category is C.CONTRADICTORY_CONDITIONS and target_detail:
        field = field_name(target_detail)
        headline = f"Conditions on {field} conflict" + (f" at {place}" if place else "")
        fix_detail = f"Reconcile the comparisons on {field} or omit the unreachable route."
        target = target.model_copy(update={"check": target_detail})
    elif category is C.NEEDS_MODEL and (place or subject):
        headline = f"{place or subject} needs a model"
        why = why or f"Model output is needed at {place or subject}; GOOGLE_API_KEY is not set."
        fix_detail = f"Set GOOGLE_API_KEY to run {place or subject}."
    elif category is C.STALE_TEST and subject:
        headline = f"{subject} no longer matches the draft"
        fix_detail = f"Regenerate {subject} from the current draft."
    elif category is C.INVALID_TEST_DATA and fixture:
        headline = f"Fixture {fixture} was refused at setup"
        fix_detail = f"Correct fixture {fixture} before rerunning {subject or 'the test'}."
    fixes = [Fix(action=action, title=fix_title, detail=fix_detail, target=target)]
    if category is C.EXPECTATION_MISMATCH and check is not None:
        fix_target = target.model_copy(update={"check": check.check})
        check_name = name_prose_references(check.check)
        detail = f"Review the expected value of {check_name} against the observed result."
        if has_expectation_value:
            fix_target = fix_target.model_copy(update={"suggested_value": expectation_value})
            detail = f"If the observed result is correct, expect {check.actual} for {check_name}."
        if expectation_prose:
            detail = f"If the workflow is right, {expectation_prose.test_fix}."
            if expectation_prose.remove_check:
                fix_target = fix_target.model_copy(update={"remove_check": True})
        fixes.append(
            Fix(
                action=A.UPDATE_EXPECTATION,
                title="Update the expected result",
                detail=detail,
                target=fix_target,
            )
        )
    elif category is C.ROUTE_DIVERGED:
        fixes.append(
            Fix(
                action=A.EDIT_WORKFLOW,
                title="Check the branch condition",
                detail=(
                    f"Review the condition for {planned or 'the expected exit'} "
                    "if the test data is correct."
                ),
                target=target,
            )
        )
    elif category is C.DATA_CHANGES_MID_RUN:
        location = f" at {place}" if place else ""
        fixes.append(
            Fix(
                action=A.EDIT_TEST_DATA,
                title="Change the test data mid-run",
                detail=(
                    f"Provide the later fixture state before the later read{location}. "
                    "Mid-run fixture swaps are not supported yet."
                ),
                target=target,
            )
        )
    elif category is C.NEEDS_MODEL:
        fixes.append(
            Fix(
                action=A.EDIT_TEST,
                title="Type the expected utterance",
                detail=(
                    f"Use explicit text for {place or subject or 'this test'} where supported "
                    "instead of model-drafted input."
                ),
                target=target.model_copy(update={"setting": None}),
            )
        )
    elif category is C.HARNESS_ERROR:
        fixes.append(
            Fix(
                action=A.REPORT_BUG,
                title="Report the harness error",
                detail=f"Include the run ID and stack trace for {subject or 'this scenario'}.",
                target=target,
            )
        )

    def render(text: str) -> str:
        if category is C.EXPECTATION_MISMATCH and check is not None:
            return text
        return name_prose_references(text)

    return Diagnosis(
        outcome=outcome,
        category=category,
        blame=blame,
        headline=_short_headline(render(headline or title)),
        why=_sentence(name_prose_references(why or evidence.detail or title)),
        step=step,
        route=route,
        evidence=evidence,
        fixes=tuple(
            Fix(
                action=fix.action,
                title=render(fix.title),
                detail=_sentence(render(fix.detail)),
                target=fix.target,
            )
            for fix in fixes
        ),
    )


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?", "…")) else f"{text}."


def _short_headline(message: str) -> str:
    line = _PROSE_SPACING.sub(
        lambda match: match[0] if match["literal"] is not None else " ", message
    ).strip()
    if len(line) > 120:
        return line[:119].rstrip() + "…"
    return line if line.endswith((".", "!", "?")) else line[:119] + "."


def route_difference(planned: Sequence[str], taken: Sequence[str]) -> DiagnosisRoute:
    index = next(
        (
            index
            for index, edges in enumerate(zip(planned, taken, strict=False))
            if edges[0] != edges[1]
        ),
        None,
    )
    if index is None and len(planned) != len(taken):
        index = min(len(planned), len(taken))
    return DiagnosisRoute(planned=tuple(planned), taken=tuple(taken), diverged_at=index)


def suggestion_diagnosis(row: TestSuggestion) -> Diagnosis | None:
    if row.diagnosis is not None:
        return Diagnosis.model_validate(row.diagnosis)
    if row.status is SuggestionStatus.UNDRIVABLE:
        return diagnose(C.NO_DRIVER, why=row.reason, headline=row.reason)
    if row.needs_model:
        return diagnose(C.NEEDS_MODEL)
    return None
