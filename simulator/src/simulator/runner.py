"""Execute a scenario's script entries through the driver and check them through the probe.

The runner owns the semantics of `tests.yaml` (graph-format §12); the world behind the two
ports is P8b's harness. A run stops at the first failed `expect` or refused action (later
checks would only cascade from it), always calls `end_scenario`, and records a transcript:
what the customer and the world did, what was said, and which nodes each entry visited. A
failure names the entry, the checks that did not hold, and the node the conversation was at.
"""

from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from traceback import format_exc
from typing import assert_never

from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    DiagnosisEvidence,
    DiagnosisRoute,
    DiagnosisStep,
    diagnose,
    name_references,
    route_difference,
)
from engine.application.builder.findings import (
    Finding,
    FindingKind,
    RouteObservation,
    classify,
    path_divergence,
    unhandled_tool_error,
)
from engine.graph.positions import Location
from simulator.assertions import Mismatch, check_assertion, check_expectation
from simulator.driver import ActionFailed, SimulationDriver
from simulator.observation import observe_final, observe_turn
from simulator.probe import Reply, SimulationProbe
from simulator.refs import UnresolvedReference, resolve_event
from simulator.results import Failure, RunStatus, ScenarioRun
from simulator.spec import (
    AdvanceEntry,
    AssertSpec,
    Attachment,
    ButtonPress,
    ContactEntry,
    ContactSpec,
    CrashEntry,
    EventEntry,
    ExpectEntry,
    FaultEntry,
    Scenario,
    ScriptEntry,
    TypedText,
    UserEntry,
    UserInput,
)
from simulator.spec.script import ENTRY_KINDS
from simulator.transcript import LineKind, Transcript

type EntryLocator = Callable[[int], Location | None]
"""Script entry index → its position in `tests.yaml`."""

CRASH_DEFERRED = "crash entries are not run yet"
ASSERT = "assert"


@dataclass(frozen=True, slots=True)
class _Deferred:
    reason: str
    entry_index: int | None = None
    location: Location | None = None


@dataclass(frozen=True, slots=True)
class _Stopped:
    """Why an entry stopped the run: the message and, for `expect`, the failed checks."""

    message: str
    checks: tuple[Mismatch, ...] = ()


@dataclass(slots=True)
class _RunState:
    transcript: Transcript = field(default_factory=Transcript)
    seen_replies: int = 0
    window: tuple[Reply, ...] = ()
    """Replies delivered in response to the last action; what `says`/`never_says` check."""
    seen_visits: Counter[str] = field(default_factory=Counter)
    seen_edges: Counter[str] = field(default_factory=Counter)


class ScenarioRunner:
    """Runs one scenario at a time against one driver/probe pair."""

    def __init__(self, *, driver: SimulationDriver, probe: SimulationProbe) -> None:
        self._driver = driver
        self._probe = probe

    async def run(
        self,
        scenario: Scenario,
        *,
        attempt: int = 1,
        locate_entry: EntryLocator | None = None,
        assert_location: Location | None = None,
        observe_route: Callable[[str | None, str | None], Awaitable[RouteObservation]]
        | None = None,
        follow_path: bool = True,
        explain_route: Callable[[str, DiagnosisRoute], Awaitable[Finding | None]] | None = None,
    ) -> ScenarioRun:
        state = _RunState()
        locate = locate_entry or (lambda _index: None)
        status: RunStatus
        failures: tuple[Failure, ...]
        findings: tuple[Finding, ...] = ()
        tool_failure: Diagnosis | None = None
        try:
            outcome = await self._run(scenario, state, locate, assert_location)
            status, failures = _classify(outcome)
            generated = scenario.generated
            if follow_path and generated is not None and observe_route is not None:
                failure = failures[0] if failures else None
                error = failure.message if failure is not None and not failure.checks else None
                if not (failure and failure.entry_kind == "start"):
                    observation = await observe_route(generated.path_id, error)
                    if error is not None and failure is not None:
                        action_diagnosis = failure.diagnosis or diagnose(
                            DiagnosisCategory.ACTION_REFUSED,
                            step=DiagnosisStep(
                                index=failure.entry_index,
                                entry_kind=failure.entry_kind,
                                node=failure.node,
                            ),
                            evidence=DiagnosisEvidence(detail=error),
                            why=name_references(
                                error,
                                observation.names,
                                nodes=(failure.node,) if failure.node else (),
                            ),
                            names=observation.names,
                        )
                        observation = replace(observation, error_diagnosis=action_diagnosis)
                    findings = classify(observation)
                observed = tuple(edge for line in state.transcript.lines for edge in line.edges)
                divergence = (
                    path_divergence(generated.path_id, generated.edges, observed)
                    if not (failure and failure.entry_kind == "start")
                    else None
                )
                if divergence is not None:
                    route = route_difference(generated.edges, observed)
                    if explain_route is not None:
                        divergence = await explain_route(generated.path_id, route) or divergence
                    if (
                        route.diverged_at in generated.data_change_edges
                        and divergence.explanation.category is DiagnosisCategory.ROUTE_DIVERGED
                    ):
                        explanation = divergence.explanation
                        divergence = replace(
                            divergence,
                            diagnosis=explanation.model_copy(
                                update={
                                    "why": "The data did not change as the route needed after "
                                    f"the earlier write. {explanation.why}"
                                }
                            ),
                        )
                    if failure is not None:
                        findings = tuple(
                            finding
                            for finding in findings
                            if finding.kind
                            not in {FindingKind.WAIT_NEVER_ENDS, FindingKind.NO_OUTCOME}
                        )
                    findings = (*findings, divergence)
                    failures = (
                        *failures,
                        Failure(
                            divergence.message,
                            node=divergence.node,
                            diagnosis=divergence.explanation,
                        ),
                    )
                    if status is RunStatus.PASSED:
                        status = RunStatus.FAILED
            elif observe_route is not None and failures and failures[0].entry_kind != "start":
                observation = await observe_route(None, None)
                if unhandled := unhandled_tool_error(observation):
                    tool_failure = unhandled.explanation
        except Exception as error:  # reporting boundary: a harness bug becomes an ERROR run
            status = RunStatus.ERROR
            message = str(error).partition("\n")[0]
            failures = (
                Failure(f"harness error: {type(error).__name__}: {message}", detail=format_exc()),
            )
            state.transcript.add(LineKind.NOTE, failures[0].message)
            if follow_path and scenario.generated is not None and observe_route is not None:
                findings = classify(
                    RouteObservation(
                        path_id=scenario.generated.path_id,
                        error=failures[0].message,
                        error_diagnosis=diagnose(
                            DiagnosisCategory.HARNESS_ERROR,
                            why=failures[0].message,
                            evidence=DiagnosisEvidence(detail=failures[0].detail),
                        ),
                    )
                )
        finally:
            await self._driver.end_scenario()
        return ScenarioRun(
            scenario.id, attempt, status, failures, state.transcript, findings, tool_failure
        )

    async def _run(
        self,
        scenario: Scenario,
        state: _RunState,
        locate: EntryLocator,
        assert_location: Location | None,
    ) -> tuple[Failure, ...] | _Deferred:
        """Failures (empty = passed) or `_Deferred` when the scenario needs a deferred entry."""
        state.transcript.add(LineKind.CONTACT, _describe_contact(scenario.contact))
        refused = await self._driver.start_scenario(scenario)
        if refused is not None:
            return (
                Failure(
                    f"scenario start refused: {refused.reason}",
                    entry_kind="start",
                    fixture_refused=refused.fixture_refused,
                ),
            )
        await self._collect(state, entry_index=None)
        for index, entry in enumerate(scenario.script):
            stopped = await self._step(entry, index, state)
            if isinstance(stopped, _Deferred):
                return _Deferred(stopped.reason, index, locate(index))
            if stopped is not None:
                root = entry.expect.root if isinstance(entry, ExpectEntry) else None
                if root and not stopped.checks[0].check.startswith(f"{root}."):
                    root = None
                failure = Failure(
                    stopped.message,
                    entry_index=index,
                    location=locate(index),
                    entry_kind=entry_kind(entry),
                    checks=stopped.checks,
                    node=await self._probe.cursor(root),
                )
                return (failure,)
        if scenario.assertion is None:
            return ()
        return await self._check_assert(scenario.assertion, state, assert_location)

    async def _step(
        self, entry: ScriptEntry, index: int, state: _RunState
    ) -> _Stopped | _Deferred | None:
        """Run one entry; why it stopped the run, `_Deferred`, or `None` to carry on."""
        add = state.transcript.add
        match entry:
            case UserEntry(user=message):
                add(LineKind.USER, _describe_input(message), entry_index=index)
                return await self._act(self._driver.send_user(message), state, index)
            case ContactEntry(contact=contact):
                add(LineKind.CONTACT, _describe_contact(contact), entry_index=index)
                return await self._act(self._driver.switch_contact(contact), state, index)
            case EventEntry(event=spec):
                event = await resolve_event(spec, self._probe)
                if isinstance(event, UnresolvedReference):
                    add(LineKind.EVENT, f"event '{spec.source}'", entry_index=index)
                    return _Stopped(event.reason)
                add(
                    LineKind.EVENT,
                    f"{event.source} {event.key} {event.status or ''}".strip(),
                    entry_index=index,
                )
                return await self._act(self._driver.post_event(event), state, index)
            case AdvanceEntry(advance=delta):
                add(LineKind.ADVANCE, str(delta), entry_index=index)
                return await self._act(self._driver.advance_clock(delta), state, index)
            case FaultEntry(fault=fault):
                add(LineKind.FAULT, f"{fault.tool} {fault.kind} x{fault.times}", entry_index=index)
                refused = await self._driver.inject_fault(fault)
                return _Stopped(refused.reason) if refused is not None else None
            case CrashEntry():
                add(LineKind.CRASH, CRASH_DEFERRED, entry_index=index)
                return _Deferred(CRASH_DEFERRED)
            case ExpectEntry(expect=spec):
                seen = await observe_turn(self._probe, spec, replies=state.window)
                mismatches = check_expectation(spec, seen)
                failed = _record_checks(state.transcript, mismatches, index)
                return _Stopped(failed, tuple(mismatches)) if failed is not None else None
            case _:
                assert_never(entry)

    async def _act(
        self, action: Awaitable[ActionFailed | None], state: _RunState, index: int
    ) -> _Stopped | None:
        refused = await action
        await self._collect(state, entry_index=index)
        return _Stopped(refused.reason) if refused is not None else None

    async def _collect(self, state: _RunState, *, entry_index: int | None) -> None:
        state.transcript.add_visits(
            _new_visits(await self._probe.visits(), state.seen_visits),
            entry_index=entry_index,
            edges=_new_visits(await self._probe.edges(), state.seen_edges),
        )
        replies = tuple(await self._probe.replies())
        state.window = replies[state.seen_replies :]
        state.seen_replies = len(replies)
        state.transcript.add_replies(state.window, entry_index=entry_index)

    async def _check_assert(
        self, spec: AssertSpec, state: _RunState, location: Location | None
    ) -> tuple[Failure, ...]:
        mismatches = check_assertion(spec, await observe_final(self._probe, spec))
        message = _record_checks(state.transcript, mismatches, None, kind=LineKind.ASSERT)
        if message is None:
            return ()
        node = await self._probe.cursor()
        return tuple(
            Failure(m.render(), location=location, entry_kind=ASSERT, checks=(m,), node=node)
            for m in mismatches
        )


def _record_checks(
    transcript: Transcript,
    mismatches: list[Mismatch],
    index: int | None,
    *,
    kind: LineKind = LineKind.EXPECT,
) -> str | None:
    if not mismatches:
        transcript.add(kind, "ok", entry_index=index)
        return None
    message = "; ".join(m.render() for m in mismatches)
    transcript.add(kind, f"FAILED {message}", entry_index=index)
    return message


def _new_visits(visits: Sequence[str], seen: Counter[str]) -> tuple[str, ...]:
    """The visits not seen before, in order; `seen` is updated. Visits are compared as a
    multiset, so a node visited again counts as new."""
    fresh: list[str] = []
    counts: Counter[str] = Counter()
    for visit in visits:
        counts[visit] += 1
        if counts[visit] > seen[visit]:
            fresh.append(visit)
    seen.clear()
    seen.update(counts)
    return tuple(fresh)


def entry_kind(entry: ScriptEntry) -> str:
    """The key that names the entry in `tests.yaml` (`user`, `event`, `expect`, …)."""
    return next(kind for kind in ENTRY_KINDS if kind in type(entry).model_fields)


def _classify(outcome: tuple[Failure, ...] | _Deferred) -> tuple[RunStatus, tuple[Failure, ...]]:
    if isinstance(outcome, _Deferred):
        failure = Failure(
            outcome.reason,
            outcome.entry_index,
            outcome.location,
            "crash",
            diagnosis=diagnose(
                DiagnosisCategory.ACTION_REFUSED,
                why="This simulator cannot run the crash action yet.",
                step=DiagnosisStep(index=outcome.entry_index, entry_kind="crash"),
            ),
        )
        return RunStatus.DEFERRED, (failure,)
    return (RunStatus.FAILED if outcome else RunStatus.PASSED), outcome


def _describe_input(message: UserInput) -> str:
    match message:
        case str():
            return message
        case ButtonPress(button=button):
            return f"[button: {button}]"
        case Attachment(attachment=name):
            return f"[attachment: {name}]"
        case TypedText(text=text, model=model):
            if model.act is None:
                return f"{text}  [model: reading]"
            return f"{text}  [model: {model.act.value}{' ' + model.intent if model.intent else ''}]"
        case _:
            assert_never(message)


def _describe_contact(contact: ContactSpec) -> str:
    parts = [contact.channel]
    if contact.mobile:
        parts.append(contact.mobile)
    if contact.conversation:
        parts.append(f"conversation {contact.conversation}")
    if contact.new:
        parts.append("new conversation")
    return " ".join(parts)
