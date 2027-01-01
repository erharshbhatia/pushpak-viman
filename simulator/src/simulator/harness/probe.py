"""`SimulationProbe` over the engine's repositories: read-only, one unit of work per read.

The scenario's traversals are the ones the `TraversalTracker` saw (the database is emptied
before every scenario, so nothing else exists). "Current traversal" is the top of the current
conversation's focus stack, or the traversal touched last (graph-format §12). Replies are the
outbound turns of the scenario's conversations; the binding is the latest inbound turn's
`understanding` (`BindingRecord`).
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Protocol
from uuid import UUID

from pydantic import JsonValue

from engine.application.builder.diagnosis import DiagnosisRoute, edge_name, field_name
from engine.application.builder.findings import Finding, RouteObservation, path_divergence
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.outcome import Completed
from engine.domain.tool_call import ToolCallStatus, ToolOpClass
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.visit import NodeVisit
from engine.graph.analysis.constraints import guard_constraint
from engine.graph.compiled import GraphRef
from engine.graph.registry import GraphRegistry
from engine.graph.spec.nodes.branch import BranchSpec
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.response.outbox import payload_message
from simulator.harness.focus import current_traversal, latest_of_root
from simulator.harness.tracker import TraversalTracker
from simulator.harness.values import read_path
from simulator.harness.visits import cursor_path, resume_edge, visit_edges, visit_paths
from simulator.probe import (
    MISSING,
    BindingRecord,
    DecisionRecord,
    Missing,
    PromptExpiry,
    Reply,
    ToolCallRecord,
)

PAGE = 500
MAX_TURNS = 1000


class MockRecords(Protocol):
    async def created_count(self, kind: str) -> int: ...


class ScenarioView(Protocol):
    """What the probe needs from the running scenario (the harness's current world)."""

    @property
    def uow_factory(self) -> UnitOfWorkFactory: ...

    @property
    def tracker(self) -> TraversalTracker: ...

    @property
    def mock(self) -> MockRecords: ...

    @property
    def conversations(self) -> Sequence[ConversationId]:
        """Every conversation the scenario opened, in opening order."""
        ...

    @property
    def current_conversation(self) -> ConversationId | None: ...

    @property
    def graph_under_test(self) -> str: ...


class HarnessProbe:
    def __init__(
        self,
        scenario: Callable[[], ScenarioView],
        *,
        coverage_graph: GraphRef | None = None,
        include_welcome: bool = True,
    ) -> None:
        self._scenario = scenario
        self._coverage_graph = coverage_graph
        self._include_welcome = include_welcome

    # --- current traversal (or the latest of a named root) ---------------------------------

    async def cursor(self, root: str | None = None) -> str | None:
        traversal = await self._traversal(root)
        return cursor_path(traversal.frames) if traversal is not None else None

    async def status(self, root: str | None = None) -> TraversalStatus | None:
        traversal = await self._traversal(root)
        return traversal.status if traversal is not None else None

    async def last_edge(self, root: str | None = None) -> str | PromptExpiry | None:
        traversal = await self._traversal(root)
        if traversal is None:
            return None
        async with self._uow() as uow:
            return resume_edge(await all_visits(uow, traversal.id))

    async def read_ctx(self, path: str, root: str | None = None) -> JsonValue | Missing:
        traversal = await self._traversal(root)
        if traversal is None:
            return MISSING
        return read_path([frame.ctx for frame in reversed(traversal.frames)], path)

    # --- scenario-wide ---------------------------------------------------------------------

    async def replies(self) -> Sequence[Reply]:
        turns = await self._turns(TurnDirection.OUT)
        replies = (_reply(turn.content, include_welcome=self._include_welcome) for turn in turns)
        return [reply for reply in replies if reply is not None]

    async def binding(self) -> BindingRecord | None:
        turns = [t for t in await self._turns(TurnDirection.IN) if t.understanding]
        if not turns:
            return None
        understanding = turns[-1].understanding or {}
        act = legacy_act(understanding)
        graph = understanding.get("target_graph")
        target = understanding.get("target_traversal_id")
        if isinstance(graph, str):
            return BindingRecord(act=str(act), target=graph)
        root = await self._root_of(UUID(target)) if isinstance(target, str) else None
        return BindingRecord(act=str(act), target=root)

    async def outcome(self, root: str | None = None) -> str | None:
        traversal = await self._latest_of(root or self._scenario().graph_under_test)
        return traversal.outcome if traversal is not None else None

    async def route_observation(
        self, path_id: str | None, error: str | None, *, names: Mapping[str, str] | None = None
    ) -> RouteObservation:
        view = self._scenario()
        traversal = await self._latest_of(view.graph_under_test)
        if traversal is None:
            return RouteObservation(path_id=path_id, error=error)
        if path_id is None and traversal.status is not TraversalStatus.FAILED:
            return RouteObservation(path_id=None, status=traversal.status)
        async with self._uow() as uow:
            calls = await _all(uow.tool_calls.list_for_traversal, traversal.id)
            visits = await all_visits(uow, traversal.id)
        by_seq = {
            visit.visit_seq: path for visit, path in zip(visits, visit_paths(visits), strict=True)
        }
        node = cursor_path(traversal.frames)
        terminal_visit = (
            visits[-1].visit_seq if visits and by_seq[visits[-1].visit_seq] == node else None
        )
        audit = visits[-1].result.get("audit") if terminal_visit is not None else None
        optional_read_failures = (
            audit.get("optional_read_failures") if isinstance(audit, dict) else None
        )
        failed_call = next(
            (
                call
                for call in calls
                if call.visit_seq == terminal_visit
                and call.status in {ToolCallStatus.FAILED, ToolCallStatus.UNKNOWN}
                and (
                    not isinstance(optional_read_failures, list)
                    or str(call.tool_call_id) not in optional_read_failures
                )
            ),
            None,
        )
        outcome = view.tracker.outcomes.get(traversal.id)
        return RouteObservation(
            path_id=path_id,
            node=node,
            status=traversal.status,
            outcome=traversal.outcome,
            stop_reason=outcome.reason if isinstance(outcome, Completed) else None,
            error=error,
            failed_tool=failed_call.operation if failed_call else None,
            tool_error=(
                ": ".join(
                    part
                    for part in (failed_call.error_category, failed_call.business_reason)
                    if part
                )
                if failed_call
                else None
            ),
            writes=tuple(
                (call.operation, by_seq.get(call.visit_seq, call.node_id))
                for call in calls
                if call.op_class is not ToolOpClass.READ
            ),
            names=names or {},
        )

    async def explain_divergence(
        self,
        path_id: str,
        route: DiagnosisRoute,
        graphs: GraphRegistry,
        *,
        names: Mapping[str, str] | None = None,
    ) -> Finding | None:
        index = route.diverged_at
        if index is None:
            return None
        planned = route.planned[index] if index < len(route.planned) else None
        taken = route.taken[index] if index < len(route.taken) else None
        source, _, destination = (planned or taken or "").partition("->")
        node_id = source.rsplit("/", 1)[-1]
        view = self._scenario()
        traversal = await self._latest_of(view.graph_under_test)
        if traversal is None:
            return path_divergence(path_id, route.planned, route.taken, names=names)
        async with self._uow() as uow:
            visits = await all_visits(uow, traversal.id)
        target, _, label = destination.rpartition(":")
        taken_target, _, taken_label = (taken or "").partition("->")[2].rpartition(":")
        occurrence = route.taken[:index].count(taken) if taken is not None else 0
        candidates = [
            (offset, visit)
            for offset, visit in enumerate(visits)
            if visit.node_id == node_id
            and (
                not taken
                or (
                    visit.edge_label == taken_label
                    and visit.to_node_id == taken_target.rsplit("/", 1)[-1]
                    and ("/" not in source or source.rsplit("/", 2)[-2] == visit.graph_id)
                )
            )
        ]
        if occurrence >= len(candidates):
            return path_divergence(path_id, route.planned, route.taken, names=names)
        offset, visit = candidates[occurrence]
        graph = graphs.get(GraphRef(visit.graph_id, visit.graph_version))
        if graph is None or (node := graph.nodes.get(node_id)) is None:
            return path_divergence(path_id, route.planned, route.taken, names=names)
        names = names or {}
        why = field = None
        switch = node.spec.switch if isinstance(node.spec, BranchSpec) else None
        edge = node.spec.edges.get(label)
        if planned is not None and taken is None:
            stopped = view.tracker.outcomes.get(traversal.id)
            reason = stopped.reason if isinstance(stopped, Completed) else None
            why = (
                f"The script ended with traversal status {traversal.status} "
                f"before reaching {edge_name(planned, names)}."
            )
            if reason:
                why += f" Runtime reason: {reason}."
        elif planned is not None and taken is not None and isinstance(switch, str):
            planned_condition = f"`{switch}` selects {label!r}"
            if "output" in visit.result:
                why = (
                    f"The plan expected {planned_condition}; "
                    f"the switch evaluated to {visit.result['output']!r}."
                )
            else:
                why = (
                    f"Expected {planned_condition}; the workflow instead went to "
                    f"{edge_name(taken, names)}."
                )
            field = switch if switch.startswith("ctx.") else None
        elif planned is not None and taken is not None and isinstance(edge, list):
            guard = next(
                (branch.when for branch in edge if branch.to == target.rsplit("/", 1)[-1]), None
            )
            if guard:
                condition = guard_constraint(guard)
                field = condition.path if condition.path.startswith("ctx.") else None
                why = (
                    f"The exit to {edge_name(planned, names)} requires `{guard}`; "
                    f"the workflow went to {edge_name(taken, names)}."
                )
                if field:
                    value = _last_branch_write(visits[: offset + 1], visit.frame_depth, field)
                    if not isinstance(value, Missing):
                        sized = condition.operator.startswith("size")
                        name = field_name(field)
                        if sized and isinstance(value, list | dict | str):
                            why += f" The last recorded count for {name} was {len(value)}."
                        elif not sized and not isinstance(value, list | dict):
                            why += f" The last recorded value of {name} was {value!r}."
        return path_divergence(
            path_id,
            route.planned,
            route.taken,
            node_label=node.spec.title,
            branch_evidence=why,
            branch_field=field,
            names=names,
        )

    async def visits(self) -> Sequence[str]:
        paths: list[str] = []
        async with self._uow() as uow:
            for traversal_id in await self._traversal_ids():
                paths.extend(visit_paths(await all_visits(uow, traversal_id)))
        return paths

    async def edges(self) -> Sequence[str]:
        edges: list[str] = []
        view = self._scenario()
        async with self._uow() as uow:
            for traversal_id in await self._traversal_ids():
                visits = await all_visits(uow, traversal_id)
                edges.extend(
                    visit_edges(
                        visits,
                        graph_id=self._coverage_graph.id
                        if self._coverage_graph
                        else view.graph_under_test,
                        version=self._coverage_graph.version if self._coverage_graph else None,
                    )
                )
        return edges

    async def tool_calls(self) -> Sequence[ToolCallRecord]:
        calls = []
        async with self._uow() as uow:
            for traversal_id in await self._traversal_ids():
                calls.extend(await _all(uow.tool_calls.list_for_traversal, traversal_id))
        calls.sort(key=lambda call: call.tool_call_id)
        return [ToolCallRecord(call.operation, call.status.value) for call in calls]

    async def decisions(self) -> Sequence[DecisionRecord]:
        decisions = []
        async with self._uow() as uow:
            for traversal_id in await self._traversal_ids():
                decisions.extend(await _all(uow.decisions.list_for_traversal, traversal_id))
        decisions.sort(key=lambda decision: decision.decision_id)
        return [DecisionRecord(d.policy_id, d.matched_rule) for d in decisions]

    async def created_count(self, kind: str) -> int:
        return await self._scenario().mock.created_count(kind)

    # --- internals -------------------------------------------------------------------------

    def _uow(self) -> UnitOfWork:
        return self._scenario().uow_factory()

    async def _traversal_ids(self) -> list[TraversalId]:
        """The scenario's traversals in creation order (UUIDv7 ids sort by time)."""
        return sorted(self._scenario().tracker.touched)

    async def _traversal(self, root: str | None) -> Traversal | None:
        view = self._scenario()
        async with self._uow() as uow:
            if root is not None:
                return await latest_of_root(uow, root, view.tracker.touched)
            return await current_traversal(uow, view.current_conversation, view.tracker.touched)

    async def _latest_of(self, graph_id: str) -> Traversal | None:
        async with self._uow() as uow:
            return await latest_of_root(uow, graph_id, self._scenario().tracker.touched)

    async def _root_of(self, traversal_id: UUID) -> str | None:
        async with self._uow() as uow:
            traversal = await uow.traversals.get(TraversalId(traversal_id))
        return traversal.graph_id if traversal is not None else None

    async def _turns(self, direction: TurnDirection) -> list[TurnRecord]:
        turns: list[TurnRecord] = []
        async with self._uow() as uow:
            for conversation in self._scenario().conversations:
                turns.extend(await uow.turns.recent(conversation, limit=MAX_TURNS))
        wanted = [turn for turn in turns if turn.direction is direction]
        return sorted(wanted, key=lambda turn: turn.turn_id)


class _Paged[T](Protocol):
    async def __call__(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[T]: ...


async def _all[T](list_page: _Paged[T], traversal_id: TraversalId) -> list[T]:
    items: list[T] = []
    after: Cursor | None = None
    while True:
        page = await list_page(traversal_id, limit=PAGE, after=after)
        items.extend(page.items)
        if page.next_cursor is None:
            return items
        after = page.next_cursor


async def all_visits(uow: UnitOfWork, traversal_id: TraversalId) -> list[NodeVisit]:
    """Every visit of the traversal, in visit order (all pages)."""
    return await _all(uow.node_visits.list_for_traversal, traversal_id)


def _reply(content: Mapping[str, JsonValue], *, include_welcome: bool) -> Reply | None:
    message = payload_message(content)
    text = message.text if include_welcome else message.context_text
    if (
        not include_welcome
        and message.welcome_length
        and not (text or message.choices or message.link or message.attachments)
    ):
        # The generated subgraph harness has its own welcome, outside the graph being checked.
        return None
    return Reply(text=text, buttons=tuple(choice.label for choice in message.choices))


def _last_branch_write(visits: Sequence[NodeVisit], depth: int, field: str) -> JsonValue | Missing:
    parts = field.removeprefix("ctx.").split(".")
    for visit in reversed(visits):
        if visit.frame_depth < depth:
            break
        writes = visit.result.get("writes")
        if visit.frame_depth != depth or not isinstance(writes, dict):
            continue
        for count in range(len(parts), 0, -1):
            key = ".".join(parts[:count])
            path = f"ctx.{key}"
            if path not in writes and key not in writes:
                continue
            value = writes.get(path, writes.get(key))
            if value is None:
                return MISSING
            for part in parts[count:]:
                if not isinstance(value, dict) or part not in value:
                    return MISSING
                value = value[part]
            return value
    return MISSING


LEGACY_ACTS = {
    "Deliver": "ANSWER",
    "Start": "NEW_INTENT",
    "PauseAndStart": "NEW_INTENT",
    "Replace": "NEW_INTENT",
    "Retry": "NEW_INTENT",
    "StartObjective": "NEW_INTENT",
    "Resume": "RESUME",
    "Cancel": "CANCEL",
    "Close": "CLOSE",
    "StartEmergency": "HAZARD",
    "PassHumanRequest": "HUMAN_REQUEST",
    "StartVoiceHandoff": "HUMAN_REQUEST",
    "Jump": "ANSWER",
    "Back": "ANSWER",
    "PersonUnavailable": "HUMAN_REQUEST",
    "PostToAgent": "AGENT",
    "PostToTeam": "AGENT_TEAM",
    "Menu": "MENU",
    "Help": "MENU",
    "LanguageChange": "LANGUAGE_CHANGE",
    "Reask": "REASK",
    "Clarify": "UNCLEAR",
    "ConfirmRepeat": "CONFIRM_REPEAT",
    "CannotHelp": "CANNOT_HELP",
    "Decline": "CANNOT_HELP",
}
"""A turn record's action kind as the older act name scenarios expect
(`expect.binding.act`). A wait's turn (`wait_turn`) delivers to the run: `ANSWER`."""


def legacy_act(understanding: Mapping[str, JsonValue]) -> str:
    plan = understanding.get("plan")
    if understanding.get("version") == 2 and isinstance(plan, Mapping):
        action = plan.get("action")
        kind = action.get("kind") if isinstance(action, Mapping) else None
        return LEGACY_ACTS.get(str(kind), str(kind).upper())
    return str(understanding.get("act"))
