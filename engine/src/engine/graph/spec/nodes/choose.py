"""`CHOOSE`: pick one option from data (`options`) or a fixed list (`choices`) (graph-format §6.4).

Each fixed answer may have its own exit `choice.<value>`; `next` is the exit of every answer
without one, required unless all have one. Each extra option needs its exit `option.<id>`.
"""

from collections.abc import Iterable, Mapping
from typing import ClassVar, Literal

from pydantic import Field, model_validator

from engine.graph.spec.common import CelSource, CtxPath, SpecModel, ctx_slot
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprSite,
    GraphFacts,
    QuestionNodeSpec,
    RefSite,
)
from engine.graph.spec.nodes.prefill import WhenKnownSpec, when_known_refs
from engine.graph.spec.nodes.registry import register_node_spec

OPTION_PREFIX = "option."
CHOICE_PREFIX = "choice."
NEXT = "next"


def _answers_problem(has_choices: bool, dynamic: tuple[object, ...]) -> str | None:
    """Why a CHOOSE's answers are not set up, or None: fixed `choices`, or all of `options`,
    `option_id` and `option_label`, never both."""
    if not has_choices and any(v is None for v in dynamic):
        return "CHOOSE needs 'options', 'option_id' and 'option_label', or 'choices'"
    if has_choices and any(v is not None for v in dynamic):
        return "CHOOSE takes either 'options' or 'choices', not both"
    return None


def _description_problem(has_choices: bool, option_description: object) -> str | None:
    """`option_description` describes options from data only."""
    if has_choices and option_description is not None:
        return "CHOOSE 'option_description' goes with 'options', not 'choices'"
    return None


def choice_label(value: str) -> str:
    """The exit of one fixed answer: `choice.<value>`, the value as listed."""
    return f"{CHOICE_PREFIX}{value}"


class ExtraOption(SpecModel):
    id: str
    label: str


@register_node_spec
class ChooseSpec(QuestionNodeSpec):
    NODE_TYPE: ClassVar[str] = "CHOOSE"

    type: Literal["CHOOSE"]
    options: CelSource | None = None
    option_id: CelSource | None = None
    option_label: str | None = None
    option_description: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Left out of the stored spec when unset, so graphs without it keep their checksum.
    Response id rendered per item (`item` in scope): a second line under the label, e.g. a
    WhatsApp list row's description. Empty text means no description for that option."""
    extra_options: list[ExtraOption] = Field(default_factory=list)
    choices: list[str] | None = None
    choice_labels: str | None = None
    first: CelSource | None = None
    save_as: CtxPath
    when_known: WhenKnownSpec | None = Field(default=None, exclude_if=lambda value: value is None)
    """Skip or confirm with a value carried in at start. Left out of the
    stored spec when unset, so graphs without it keep their checksum."""

    @model_validator(mode="after")
    def _options_or_choices(self) -> "ChooseSpec":
        problem = _answers_problem(
            self.choices is not None, (self.options, self.option_id, self.option_label)
        )
        problem = problem or _description_problem(self.choices is not None, self.option_description)
        if problem is not None:
            raise ValueError(problem)
        return self

    @classmethod
    def shape_problems(cls, raw: Mapping[str, object]) -> tuple[str, ...]:
        dynamic = tuple(raw.get(key) for key in ("options", "option_id", "option_label"))
        problem = _answers_problem(raw.get("choices") is not None, dynamic) or (
            _description_problem(raw.get("choices") is not None, raw.get("option_description"))
        )
        return () if problem is None else (problem,)

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield from super().own_expression_sites()
        if self.options is not None:
            yield ExprSite(("options",), self.options)
        if self.option_id is not None:
            yield ExprSite(("option_id",), self.option_id, locals=frozenset({"item"}))
        if self.first is not None:
            yield ExprSite(("first",), self.first)

    def answer_labels(self) -> frozenset[str]:
        """`choice.<value>` for every fixed answer; none for options from data."""
        return frozenset(choice_label(c) for c in self.choices or ())

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        saves = label == NEXT or label in self.answer_labels()
        return frozenset({ctx_slot(self.save_as)}) if saves else frozenset()

    def response_refs(self) -> Iterable[RefSite]:
        yield from super().response_refs()
        if self.option_label is not None:
            yield RefSite(("option_label",), self.option_label, per_item=True)
        if self.option_description is not None:
            yield RefSite(("option_description",), self.option_description, per_item=True)
        if self.choice_labels is not None:
            yield RefSite(("choice_labels",), self.choice_labels, per_item=True)
        for index, extra in enumerate(self.extra_options):
            yield RefSite(("extra_options", index, "label"), extra.label)
        yield from when_known_refs(self.when_known)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        extra = frozenset(OPTION_PREFIX + option.id for option in self.extra_options)
        answers = self.answer_labels()
        hints = {
            OPTION_PREFIX + option.id: f"the customer can choose '{option.id}': say where it leads"
            for option in self.extra_options
        }
        without_exit = [c for c in self.choices or () if choice_label(c) not in self.edges]
        if self.choices and not without_exit:
            return EdgePolicy(required=extra, optional=answers | {NEXT}, hints=hints)
        if answers & set(self.edges):
            hints[NEXT] = _next_hint(without_exit)
        return EdgePolicy(required=extra | {NEXT}, optional=answers, hints=hints)


def _next_hint(without_exit: list[str]) -> str:
    named = ", ".join(f"'{c}'" for c in without_exit)
    return (
        f"answers without their own exit ({named}) follow 'next': add 'next' for them, "
        f"or a '{CHOICE_PREFIX}<answer>' exit for each"
    )
