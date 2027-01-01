"""Shared by the dialogue executors: build the question a node yields."""

from collections.abc import Mapping, Sequence

from engine.domain.outcome import ChoiceOption, NeedInput, SlotSchema
from engine.domain.values import JsonValue
from engine.nodes.context import NodeContext
from engine.nodes.ports import RenderError
from engine.nodes.results import Fail, Yield


def ask(
    ctx: NodeContext,
    prompt_id: str,
    *,
    attempt: int,
    slot: SlotSchema | None = None,
    options: Sequence[ChoiceOption] = (),
    state: Mapping[str, JsonValue] | None = None,
) -> Yield | Fail:
    prompt = ctx.render(prompt_id)
    if isinstance(prompt, RenderError):
        return Fail(prompt.fail_reason(f"prompt '{prompt_id}'"))
    question = NeedInput(
        node_id=ctx.node.id,
        node_type=ctx.node.node_type,
        prompt=prompt,
        slot=slot,
        options=tuple(options),
        attempt=attempt,
    )
    return Yield(question, attempt=attempt, state=dict(state or {}))
