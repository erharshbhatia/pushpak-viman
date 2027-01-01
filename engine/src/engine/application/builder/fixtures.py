"""The tenant extension port for packaged and synthesized test data."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field, RootModel

from engine.application.builder.ports import InlineFixture, PreviewWorlds
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.domain.coverage import Constraint
from engine.domain.graph_check import candidate_checksum
from engine.domain.graph_record import GraphDraft
from engine.domain.ids import IdGenerator
from engine.domain.model_call import ModelPurpose
from engine.domain.test_fixture import FixtureOrigin, TestFixture
from engine.domain.values import JsonValue
from engine.graph.diagnostics import Diagnostic, Severity
from engine.models.port import (
    ModelCallScope,
    ModelClient,
    ModelFailure,
    StructuredRequest,
    TextPart,
)
from engine.models.tiers import Tier
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Existing, Page
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

_ID_LIMIT = 128
_ID = re.compile(rf"[a-zA-Z0-9][a-zA-Z0-9_.-]{{0,{_ID_LIMIT - 1}}}")
_ID_FORMAT = (
    f"Start with a letter or number. Use only letters, numbers, underscores, "
    f"hyphens and periods, up to {_ID_LIMIT} characters."
)


async def collect_fixtures(
    uow: UnitOfWork,
    tenant_id: str,
    scenarios: Sequence[JsonValue],
) -> dict[str, InlineFixture]:
    collected: dict[str, InlineFixture] = {}
    for scenario in scenarios:
        fixture = scenario.get("fixture") if isinstance(scenario, dict) else None
        ref = fixture.get("ref") if isinstance(fixture, dict) else None
        if isinstance(ref, str) and ref not in collected:
            inline = await stored_inline_fixture(uow, tenant_id, ref)
            if inline is not None:
                collected[ref] = inline
    return collected


async def stored_inline_fixture(
    uow: UnitOfWork, tenant_id: str, fixture_id: str
) -> InlineFixture | None:
    row = await uow.test_fixtures.get(tenant_id, fixture_id)
    if row is None:
        return None
    return await _resolve_base(uow, row)


async def _resolve_base(uow: UnitOfWork, fixture: TestFixture) -> InlineFixture | None:
    patches = [fixture.data]
    seen = {fixture.id}
    base = fixture.base
    while base is not None:
        if base in seen:
            return None
        row = await uow.test_fixtures.get(fixture.tenant_id, base)
        if row is None:
            break
        seen.add(base)
        patches.append(row.data)
        base = row.base
    data: dict[str, JsonValue] = {}
    for patch in reversed(patches):
        data = _overlay(data, patch)
    return InlineFixture(base=base, data=data)


def _overlay(data: Mapping[str, JsonValue], patch: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    result = dict(data)
    for key, value in patch.items():
        inherited = result.get(key)
        result[key] = (
            _overlay(inherited, value)
            if isinstance(inherited, dict) and isinstance(value, dict)
            else value
        )
    return result


def fixture_bound_checksum(
    draft: GraphDraft, fixtures: Mapping[str, InlineFixture], *, scenario_ids: Sequence[str] = ()
) -> str:
    return candidate_checksum(
        draft.spec,
        draft.scenarios,
        fixtures={ref: fixture.to_json() for ref, fixture in fixtures.items()},
        scenario_ids=scenario_ids,
    )


async def draft_check_checksum(
    uow: UnitOfWork, draft: GraphDraft, *, scenario_ids: Sequence[str] = ()
) -> str:
    return fixture_bound_checksum(
        draft,
        await collect_fixtures(uow, draft.tenant_id, draft.scenarios),
        scenario_ids=scenario_ids,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureInfo:
    id: str
    covers: Mapping[str, Sequence[str]] = field(default_factory=dict)
    title: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureDraft:
    data: Mapping[str, JsonValue]
    base: str | None = None
    covers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Unsatisfiable:
    reason: str
    constraint: str | None = None
    hint: str | None = None


class PackagedFixture(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def covers(self) -> Mapping[str, Sequence[str]]: ...


def closest_packaged(
    candidates: Sequence[PackagedFixture], intent: str | None, tools: set[str]
) -> str | None:
    closest = max(
        candidates,
        key=lambda fixture: (
            intent in fixture.covers.get("intents", ()),
            len(tools.intersection(fixture.covers.get("tools", ()))),
        ),
        default=None,
    )
    return closest.id if closest is not None else None


@runtime_checkable
class _SynthesisFailure(Protocol):
    @property
    def reason(self) -> str: ...


class _SynthesizedFixture(Protocol):
    @property
    def data(self) -> Mapping[str, JsonValue]: ...

    @property
    def base(self) -> str | None: ...


class FixtureSynthesizer(Protocol):
    """An adapter may also implement `FixtureValidator.validate`."""

    def packaged(self) -> Sequence[PackagedFixture]: ...

    def synthesize(
        self, constraints: Sequence[dict[str, JsonValue]], base_hint: str | None
    ) -> _SynthesizedFixture | _SynthesisFailure: ...


@dataclass(frozen=True)
class FixtureProblem:
    field: str
    message: str
    value: JsonValue | None = None
    fixture: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureDiagnostic(Diagnostic):
    field: str | None = None
    value: JsonValue | None = None
    fixture: int | None = None


@runtime_checkable
class FixtureValidator(Protocol):
    def validate(self, base: str | None, data: Mapping[str, JsonValue]) -> list[FixtureProblem]: ...


def synthesize_fixture(
    adapter: FixtureSynthesizer, constraints: Sequence[Constraint], base_hint: str | None
) -> FixtureDraft | Unsatisfiable:
    result = adapter.synthesize(
        [
            {
                "path": c.path,
                "op": "count==" if c.operator == "size==" else c.operator.removeprefix("size"),
                "value": c.value,
                "writer_node": c.writer_node,
                "tool": c.tool,
                "field": "count" if c.operator.startswith("size") and not c.field else c.field,
            }
            for c in constraints
        ],
        base_hint,
    )
    if isinstance(result, _SynthesisFailure):
        return Unsatisfiable(
            result.reason, getattr(result, "constraint", None), getattr(result, "hint", None)
        )
    return FixtureDraft(
        base=result.base,
        data=result.data,
        covers=tuple(dict.fromkeys(c.tool for c in constraints if c.tool is not None)),
    )


class _DescribedFixture(BaseModel):
    data_json: str = Field(description="A JSON object with only synthetic mock data")


class _FixtureData(RootModel[dict[str, JsonValue]]):
    pass


class FixtureService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        ids: IdGenerator,
        synthesizer: FixtureSynthesizer | None,
        model: Callable[[], ModelClient] | None,
        *,
        preview_worlds: PreviewWorlds | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id
        self._ids = ids
        self._synthesizer = synthesizer
        self._model = model
        self._preview_worlds = preview_worlds

    def packaged(self) -> Sequence[PackagedFixture]:
        return self._synthesizer.packaged() if self._synthesizer is not None else ()

    @property
    def can_synthesize(self) -> bool:
        return self._synthesizer is not None

    def synthesize(
        self, constraints: Sequence[Constraint], base_hint: str | None = None
    ) -> FixtureDraft | Unsatisfiable:
        if self._synthesizer is None:
            return Unsatisfiable("no fixture synthesizer")
        return synthesize_fixture(self._synthesizer, constraints, base_hint)

    def generated(self, draft: FixtureDraft, *, actor: str) -> TestFixture | Refused:
        return self._fixture(f"generated-{self._ids.new()}", draft, FixtureOrigin.GENERATED, actor)

    async def list(self, *, limit: int, after: Cursor | None = None) -> Page[TestFixture]:
        async with self._uow_factory() as uow:
            return await uow.test_fixtures.list_for(self._tenant_id, limit=limit, after=after)

    async def get(self, fixture_id: str) -> TestFixture | None:
        async with self._uow_factory() as uow:
            return await uow.test_fixtures.get(self._tenant_id, fixture_id)

    async def create(
        self,
        fixture_id: str,
        draft: FixtureDraft,
        *,
        actor: str,
        origin: FixtureOrigin = FixtureOrigin.HAND,
    ) -> TestFixture | Conflict | Refused:
        fixture = self._fixture(fixture_id, draft, origin, actor)
        if isinstance(fixture, Refused):
            return fixture
        if await self._has_packaged_id(fixture_id):
            reason = f"fixture id {fixture_id!r} is reserved for a packaged fixture"
            return Refused(
                reason,
                RefusalCode.INVALID,
                (
                    FixtureDiagnostic(
                        code="FIXTURE_ID",
                        severity=Severity.ERROR,
                        message="Choose a different ID. This ID belongs to a packaged fixture.",
                        yaml_path="body.id",
                        field="id",
                        value=fixture_id,
                    ),
                ),
            )
        try:
            async with self._uow_factory() as uow:
                if fixture.base is not None:
                    await uow.test_fixtures.lock_inheritance(self._tenant_id)
                refused = await self._validate(uow, fixture)
                if refused is not None:
                    return refused
                result = await uow.test_fixtures.create(fixture)
                if isinstance(result, Existing):
                    return Conflict(f"fixture {fixture_id!r} already exists")
                await uow.commit()
        except ConcurrencyConflict:
            return Conflict(f"fixture {fixture_id!r} changed; reload it")
        return fixture

    async def update(
        self,
        fixture_id: str,
        draft: FixtureDraft,
        *,
        revision: int | None,
    ) -> TestFixture | Missing | Conflict | Refused:
        try:
            async with self._uow_factory() as uow:
                if draft.base is not None:
                    await uow.test_fixtures.lock_inheritance(self._tenant_id)
                row = await uow.test_fixtures.get(self._tenant_id, fixture_id)
                if row is None:
                    return Missing(f"fixture {fixture_id!r} was not found")
                changed = self._fixture(fixture_id, draft, row.origin, row.created_by)
                if isinstance(changed, Refused):
                    return changed
                refused = await self._validate(uow, changed)
                if refused is not None:
                    return refused
                saved = await uow.test_fixtures.save(
                    replace(changed, revision=row.revision),
                    expected_revision=revision if revision is not None else row.revision,
                )
                await uow.commit()
        except NotFound:
            return Missing(f"fixture {fixture_id!r} was not found")
        except ConcurrencyConflict:
            return Conflict(f"fixture {fixture_id!r} changed; reload it")
        return saved

    async def delete(self, fixture_id: str, *, revision: int | None) -> Missing | Conflict | None:
        try:
            async with self._uow_factory() as uow:
                row = await uow.test_fixtures.get(self._tenant_id, fixture_id)
                if row is None:
                    return Missing(f"fixture {fixture_id!r} was not found")
                await uow.test_fixtures.delete(
                    self._tenant_id,
                    fixture_id,
                    expected_revision=revision if revision is not None else row.revision,
                )
                await uow.commit()
        except NotFound:
            return Missing(f"fixture {fixture_id!r} was not found")
        except ConcurrencyConflict:
            return Conflict(f"fixture {fixture_id!r} changed; reload it")
        return None

    @property
    def model_configured(self) -> bool:
        return self._model is not None

    async def describe(
        self,
        description: str,
        *,
        base: str | None,
        actor: str,
    ) -> TestFixture | Conflict | Refused:
        if self._model is None:
            return Refused("no model is configured")
        result = await self._model().structured(
            StructuredRequest(
                tier=Tier.UNDERSTANDING,
                output_schema=_DescribedFixture,
                instructions=(
                    "Create synthetic fixture data for a mock test world from the description. "
                    "Return a JSON object encoded as data_json. Never include real customer data."
                ),
                context=(TextPart(description),),
                scope=ModelCallScope(
                    tenant_id=self._tenant_id,
                    purpose=ModelPurpose.UNDERSTANDING,
                    prompt_ref="builder.describe-fixture@1",
                    author=actor,
                ),
            )
        )
        if isinstance(result, ModelFailure):
            return Refused("the model could not describe a fixture")
        try:
            data = _FixtureData.model_validate_json(result.value.data_json).root
        except ValueError:
            return Refused("the model did not return a JSON object", RefusalCode.INVALID)
        return await self.create(
            f"described-{self._ids.new()}",
            FixtureDraft(base=base, data=data),
            actor=actor,
            origin=FixtureOrigin.DESCRIBED,
        )

    def _fixture(
        self,
        fixture_id: str,
        draft: FixtureDraft,
        origin: FixtureOrigin,
        actor: str,
    ) -> TestFixture | Refused:
        for name, value in (("id", fixture_id), ("base", draft.base)):
            if value is not None and not _ID.fullmatch(value):
                return Refused(
                    "fixture ids must be short identifiers",
                    RefusalCode.INVALID,
                    (
                        Diagnostic(
                            code="FIXTURE_ID_FORMAT",
                            severity=Severity.ERROR,
                            message=_ID_FORMAT,
                            yaml_path=f"body.{name}",
                        ),
                    ),
                )
        if draft.base == fixture_id:
            return Refused("a fixture cannot use itself as its base", RefusalCode.INVALID)
        if any(not field.strip() for field in draft.covers):
            return Refused("fixture coverage values must not be blank", RefusalCode.INVALID)
        return TestFixture(
            id=fixture_id,
            tenant_id=self._tenant_id,
            base=draft.base,
            data=dict(draft.data),
            covers=tuple(dict.fromkeys(draft.covers)),
            origin=origin,
            created_by=actor,
        )

    async def _has_packaged_id(self, fixture_id: str) -> bool:
        if self._synthesizer is None and self._preview_worlds is not None:
            options = await self._preview_worlds.options()
            return any(option.id == fixture_id for option in options.fixtures)
        return any(option.id == fixture_id for option in self.packaged())

    async def _validate(self, uow: UnitOfWork, fixture: TestFixture) -> Refused | None:
        resolved = await _resolve_base(uow, fixture)
        reason = message = None
        if resolved is None:
            reason = f"cyclic fixture base {fixture.base!r}"
            message = "Choose a base that does not inherit from this fixture."
        elif resolved.base is not None and not await self._has_packaged_id(resolved.base):
            reason = f"unknown fixture base {resolved.base!r}"
            message = f"Base fixture {resolved.base!r} was not found. Choose an existing fixture."
        if reason is not None and message is not None:
            return Refused(
                reason,
                RefusalCode.INVALID,
                (
                    Diagnostic(
                        code="FIXTURE_BASE",
                        severity=Severity.ERROR,
                        message=message,
                        yaml_path="body.base",
                    ),
                ),
            )
        adapter: object = self._synthesizer
        if resolved is not None and isinstance(adapter, FixtureValidator):
            diagnostics = tuple(
                FixtureDiagnostic(
                    code="FIXTURE_DATA",
                    severity=Severity.ERROR,
                    message=problem.message,
                    yaml_path=problem.field,
                    value=getattr(problem, "value", None),
                    fixture=getattr(problem, "fixture", None),
                )
                for problem in adapter.validate(resolved.base, resolved.data)
            )
            if diagnostics:
                return Refused("the fixture data is invalid", RefusalCode.INVALID, diagnostics)
        return None
