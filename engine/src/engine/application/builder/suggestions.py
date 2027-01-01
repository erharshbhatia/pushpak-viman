"""Store generated routes separately from the draft suite until explicitly accepted."""

from collections.abc import Callable
from uuid import UUID

from engine.application.builder.catalog_views import EventSourceInfo
from engine.application.builder.coverage import CoverageService
from engine.application.builder.diagnosis import (
    DiagnosisCategory,
    DiagnosisEvidence,
    DiagnosisStep,
    diagnose,
    graph_node_names,
    node_name,
)
from engine.application.builder.drafts import DraftService
from engine.application.builder.fixtures import FixtureService, Unsatisfiable, closest_packaged
from engine.application.builder.generation import (
    GenerationWorld,
    ScenarioSynthesizer,
    StatusControl,
    fixture_condition,
)
from engine.application.builder.results import Conflict, Missing, Refused
from engine.application.builder.utterances import UtteranceService
from engine.domain.coverage import CoverageCriterion, EdgeDriver
from engine.domain.graph_check import candidate_checksum
from engine.domain.graph_record import GraphDraft
from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.domain.ids import IdGenerator
from engine.domain.test_fixture import TestFixture
from engine.domain.values import JsonValue
from engine.graph.analysis.paths import MAX_PATHS, enumerate_paths
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created
from engine.persistence.ports.uow import UnitOfWorkFactory


class SuggestionService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        ids: IdGenerator,
        drafts: DraftService,
        coverage: CoverageService,
        events: Callable[[], tuple[EventSourceInfo, ...]],
        utterances: UtteranceService,
        fixtures: FixtureService,
        generation_use_model: bool,
        status_controls: tuple[StatusControl, ...] = (),
    ) -> None:
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id
        self._ids = ids
        self._drafts = drafts
        self._coverage = coverage
        self._events = events
        self._utterances = utterances
        self._synthesizer = ScenarioSynthesizer()
        self._fixtures = fixtures
        self._generation_use_model = generation_use_model
        self._status_controls = status_controls

    async def generate(
        self,
        graph_id: str,
        *,
        criterion: CoverageCriterion,
        k: int,
        max_paths: int,
        use_model: bool | None,
        actor: str,
    ) -> tuple[TestSuggestion, ...] | Missing | Refused | Conflict:
        async with self._uow_factory() as uow:
            current = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if current is None:
                return Missing(f"{graph_id} has no draft")
            world = await self._coverage.world(uow, current.spec)
        if isinstance(world, Refused):
            return world
        checksum = candidate_checksum(current.spec, ())
        existing = await self.list(graph_id)
        if not isinstance(existing, tuple):
            return existing
        by_route = {(row.path_id, row.criterion): row for row in existing}
        events = self._events()
        rows: list[TestSuggestion] = []
        proposals: dict[str, tuple[TestSuggestion, TestSuggestion | None, TestFixture | None]] = {}
        packaged = self._fixtures.packaged()
        examples = _fixture_examples(current.scenarios)
        inline_example = (
            await self._inline_fixture_example(current.scenarios)
            if not self._fixtures.can_synthesize and not examples
            else None
        )
        use_model = self._generation_use_model if use_model is None else use_model
        names = graph_node_names(world.graph, world.subgraphs.get)
        for path in enumerate_paths(
            world.graph,
            criterion,
            k=k,
            max_paths=max_paths,
            subgraphs=world.subgraphs,
        ):
            prior = by_route.get((path.id, criterion))
            if prior is not None and prior.status in {
                SuggestionStatus.ACCEPTED,
                SuggestionStatus.DISMISSED,
            }:
                rows.append(prior)
                continue
            sample = None
            if use_model and any(
                step.driver in {EdgeDriver.TEXT, EdgeDriver.MODEL} for step in path.steps
            ):
                samples = await self._utterances.draft(
                    f"Intent: {path.intent}. Route: {' -> '.join(path.nodes)}.",
                    actor=actor,
                )
                sample = samples[0] if samples else None
            generated = self._synthesizer.from_path(
                path,
                GenerationWorld(
                    world, events, model_utterance=sample, status_controls=self._status_controls
                ),
            )
            reason = generated.reason
            diagnosis = generated.diagnosis
            scenario = dict(generated.scenario)
            fixture_ref = None
            fixture = None
            base_hint = next(iter(examples), None)
            if base_hint is None:
                base_hint = closest_packaged(
                    packaged,
                    path.intent,
                    {step.tool for step in path.steps if step.tool is not None},
                )
            literal = tuple(c for c in generated.constraints if not isinstance(c.value, dict))
            counts = tuple(c for c in literal if c.operator.startswith("size"))
            has_fixture = base_hint is not None or inline_example is not None
            can_use_fixture = has_fixture and not self._fixtures.can_synthesize
            if reason is None and not generated.needs_model and literal and not can_use_fixture:
                fixture_draft = self._fixtures.synthesize(literal, base_hint)
                if isinstance(fixture_draft, Unsatisfiable) and counts and counts != literal:
                    fixture_draft = self._fixtures.synthesize(counts, base_hint)
                if isinstance(fixture_draft, Unsatisfiable):
                    if base_hint is None or counts:
                        reason = fixture_draft.reason
                        constrained = next((step for step in path.steps if step.constraints), None)
                        conditions = tuple(
                            dict.fromkeys(
                                fixture_condition(
                                    constraint,
                                    repr(
                                        node_name(constraint.writer_node or step.edge.source, names)
                                    ),
                                )
                                for step in path.steps
                                for constraint in step.constraints
                                if constraint in literal
                            )
                        )
                        condition = "; ".join(conditions) or fixture_condition(
                            literal[0],
                            f"'{node_name(literal[0].writer_node, names)}'"
                            if literal[0].writer_node
                            else "the workflow",
                        )
                        diagnosis = diagnose(
                            DiagnosisCategory.DATA_UNSATISFIABLE,
                            why=f"{reason.rstrip('.')}. The route requires that {condition}.",
                            step=DiagnosisStep(
                                node=constrained.edge.source if constrained else None,
                                node_label=node_name(constrained.edge.source, names)
                                if constrained
                                else None,
                                expected_edge=constrained.edge.id if constrained else None,
                            ),
                            target_detail=f"the route requirement that {condition}",
                            action_detail=fixture_draft.hint,
                            evidence=DiagnosisEvidence(detail=fixture_draft.constraint),
                            names=names,
                        )
                else:
                    fixture = self._fixtures.generated(fixture_draft, actor=actor)
                    if isinstance(fixture, Refused):
                        reason = fixture.reason
                    else:
                        fixture_ref = fixture.id
                        scenario["fixture"] = {"ref": fixture.id}
            if fixture_ref is None and base_hint is not None:
                scenario["fixture"] = base_hint
                if base_hint in examples:
                    scenario.update(examples[base_hint])
            elif fixture_ref is None and inline_example is not None:
                scenario.update(inline_example)
            if reason is not None and diagnosis is None:
                first_constraint = literal[0] if literal else None
                detail = (
                    fixture_condition(
                        first_constraint,
                        f"'{node_name(first_constraint.writer_node, names)}'"
                        if first_constraint.writer_node
                        else "the workflow",
                    )
                    if first_constraint
                    else base_hint or f"route {path.id}"
                )
                diagnosis = diagnose(
                    DiagnosisCategory.DATA_UNSATISFIABLE, why=reason, target_detail=detail
                )
            if generated.needs_model and diagnosis is None:
                diagnosis = diagnose(DiagnosisCategory.NEEDS_MODEL)
            stored_reason = diagnosis.headline if diagnosis is not None else None
            if (
                prior is not None
                and stored_reason == prior.reason
                and generated.needs_model == prior.needs_model
                and (
                    prior.fixture_ref is None
                    or await self._fixtures.get(prior.fixture_ref) is not None
                )
                and (
                    prior.scenario == scenario
                    or (
                        fixture_ref is not None
                        and prior.fixture_ref is not None
                        and {
                            key: value for key, value in prior.scenario.items() if key != "fixture"
                        }
                        == {key: value for key, value in scenario.items() if key != "fixture"}
                    )
                )
            ):
                rows.append(prior)
                continue
            row = TestSuggestion(
                id=self._ids.new(),
                tenant_id=self._tenant_id,
                graph_id=graph_id,
                draft_revision=current.revision,
                spec_checksum=checksum,
                path_id=path.id,
                criterion=criterion,
                scenario=scenario,
                fixture_ref=fixture_ref,
                reason=stored_reason,
                status=SuggestionStatus.UNDRIVABLE if reason else SuggestionStatus.NEW,
                needs_model=generated.needs_model,
                diagnosis=diagnosis.model_dump(mode="json") if diagnosis is not None else None,
            )
            rows.append(row)
            proposals[path.id] = (row, prior, fixture if isinstance(fixture, TestFixture) else None)
        try:
            async with self._uow_factory() as uow:
                latest = await uow.graph_drafts.get(self._tenant_id, graph_id)
                if latest is None or latest.revision != current.revision:
                    return Conflict(f"{graph_id}'s draft changed during generation; reload it")
                stored: dict[str, TestSuggestion] = {}
                for path_id, (row, prior, fixture) in sorted(proposals.items()):
                    result = await uow.graph_test_suggestions.create(
                        row, replace_id=prior.id if prior is not None else None
                    )
                    if isinstance(result, Created) and fixture is not None:
                        await uow.test_fixtures.create(fixture)
                    stored[path_id] = result.value
                await uow.commit()
        except ConcurrencyConflict:
            return Conflict(f"{graph_id}'s suggestions changed during generation; reload them")
        return tuple(stored.get(row.path_id, row) for row in rows)

    async def list(self, graph_id: str) -> tuple[TestSuggestion, ...] | Missing:
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return Missing(f"{graph_id} has no draft")
            return await uow.graph_test_suggestions.list_for(
                self._tenant_id,
                graph_id,
                candidate_checksum(draft.spec, ()),
                limit=MAX_PATHS,
            )

    async def accept(
        self,
        suggestion_id: UUID,
        *,
        revision: int | None,
        actor: str,
    ) -> GraphDraft | Conflict | Missing | Refused:
        try:
            async with self._uow_factory() as uow:
                suggestions = uow.graph_test_suggestions
                row = await suggestions.get(self._tenant_id, suggestion_id)
                if row is None:
                    return Missing("the suggestion was not found")
                if row.status is not SuggestionStatus.NEW:
                    return Refused(f"a {row.status.value} suggestion cannot be accepted")
                draft = await uow.graph_drafts.get(self._tenant_id, row.graph_id)
                if draft is None:
                    return Missing(f"{row.graph_id} has no draft")
                if candidate_checksum(draft.spec, ()) != row.spec_checksum:
                    return Conflict("the graph changed since this suggestion was generated")
                if any(
                    isinstance(s, dict) and s.get("id") == row.scenario["id"]
                    for s in draft.scenarios
                ):
                    return Conflict("the draft already has a scenario with this id")
                saved = await self._drafts.save_in(
                    uow,
                    draft.graph_id,
                    spec=draft.spec,
                    layout=draft.layout,
                    scenarios=(*draft.scenarios, dict(row.scenario)),
                    expected_revision=draft.revision if revision is None else revision,
                    actor=actor,
                )
                if not isinstance(saved, GraphDraft):
                    return saved
                marked = await suggestions.mark(
                    self._tenant_id,
                    suggestion_id,
                    expected=SuggestionStatus.NEW,
                    status=SuggestionStatus.ACCEPTED,
                )
                if marked is None:
                    return Conflict("the suggestion changed before it could be accepted")
                await uow.commit()
        except ConcurrencyConflict:
            return Conflict("the draft or suggestion changed; reload it")
        return saved

    async def dismiss(self, suggestion_id: UUID) -> TestSuggestion | Conflict | Missing | Refused:
        try:
            async with self._uow_factory() as uow:
                suggestions = uow.graph_test_suggestions
                row = await suggestions.get(self._tenant_id, suggestion_id)
                if row is None:
                    return Missing("the suggestion was not found")
                if row.status is SuggestionStatus.DISMISSED:
                    return row
                if row.status is SuggestionStatus.ACCEPTED:
                    return Refused("an accepted suggestion cannot be dismissed")
                changed = await suggestions.mark(
                    self._tenant_id,
                    suggestion_id,
                    expected=row.status,
                    status=SuggestionStatus.DISMISSED,
                )
                if changed is None:
                    return Conflict("the suggestion changed before it could be dismissed")
                await uow.commit()
        except ConcurrencyConflict:
            return Conflict("the suggestion changed; reload it")
        return changed

    async def _inline_fixture_example(
        self, scenarios: tuple[JsonValue, ...]
    ) -> dict[str, JsonValue] | None:
        for scenario in scenarios:
            fixture = scenario.get("fixture") if isinstance(scenario, dict) else None
            if not isinstance(fixture, dict) or not isinstance(scenario, dict):
                continue
            ref = fixture.get("ref")
            if (isinstance(ref, str) and await self._fixtures.get(ref) is not None) or (
                isinstance(fixture.get("base"), str) and isinstance(fixture.get("patch"), dict)
            ):
                example: dict[str, JsonValue] = {"fixture": fixture}
                if isinstance(contact := scenario.get("contact"), dict):
                    example["contact"] = contact
                return example
        return None


def _fixture_examples(scenarios: tuple[JsonValue, ...]) -> dict[str, dict[str, JsonValue]]:
    examples: dict[str, dict[str, JsonValue]] = {}
    for scenario in scenarios:
        if isinstance(scenario, dict):
            fixture = scenario.get("fixture")
            if isinstance(fixture, str) and fixture not in examples:
                contact = scenario.get("contact")
                examples[fixture] = {"contact": contact} if isinstance(contact, dict) else {}
    return examples
