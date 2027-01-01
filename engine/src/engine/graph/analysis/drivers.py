"""Classify edge labels by the input that drives the node."""

from engine.domain.coverage import Constraint, EdgeDriver, EdgeRef, PathStep
from engine.graph.compiled import CompiledNode
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.agent import AgentSpec
from engine.graph.spec.nodes.choose import CHOICE_PREFIX, OPTION_PREFIX, ChooseSpec, choice_label
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.graph.spec.nodes.extract import ExtractSpec
from engine.graph.spec.nodes.fetch import BUSINESS_ERROR_PREFIX, FetchSpec
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.graph.spec.nodes.wait_event import HINT_PREFIX, WaitEventSpec
from engine.graph.spec.nodes.wait_timer import WaitTimerSpec


def classify_edge(
    node: CompiledNode, edge: EdgeRef, *, constraints: tuple[Constraint, ...] = ()
) -> PathStep:
    spec, label = node.spec, edge.label
    if label == "prompt_expiry":
        return PathStep(edge, EdgeDriver.PROMPT_EXPIRY)
    if isinstance(spec, HandoffSpec) and label == "sla_breach":
        return PathStep(edge, EdgeDriver.TIMER, duration=spec.sla or "15m")
    if isinstance(spec, WaitEventSpec):
        if label == "timeout":
            return PathStep(edge, EdgeDriver.TIMER, duration=spec.timeout)
        if label == "turn":
            return PathStep(edge, EdgeDriver.TEXT)
        source = label.removeprefix(HINT_PREFIX) if label.startswith(HINT_PREFIX) else spec.source
        return PathStep(edge, EdgeDriver.EVENT, source=source)
    if isinstance(spec, WaitTimerSpec):
        return (
            PathStep(edge, EdgeDriver.TEXT)
            if label == "turn"
            else PathStep(edge, EdgeDriver.TIMER, duration=spec.duration)
        )
    if isinstance(spec, ConfirmSpec) and label in {"yes", "no"}:
        return PathStep(edge, EdgeDriver.BUTTON, button=label)
    if isinstance(spec, (CollectSpec, ChooseSpec, ConfirmSpec)) and label == "timeout":
        return PathStep(edge, EdgeDriver.PROMPT_EXPIRY)
    if isinstance(spec, ChooseSpec):
        if label.startswith((OPTION_PREFIX, CHOICE_PREFIX)):
            return PathStep(edge, EdgeDriver.BUTTON, button=label.split(".", 1)[1])
        if label == "next":
            conditions = [
                c
                for c in constraints
                if c.path == spec.save_as
                and c.operator in {"==", "!="}
                and isinstance(c.value, str)
            ]
            answer = next(
                (
                    choice
                    for choice in spec.choices or ()
                    if choice_label(choice) not in node.edges
                    and all((choice == c.value) == (c.operator == "==") for c in conditions)
                ),
                None,
            )
            return PathStep(edge, EdgeDriver.BUTTON, button=answer)
    if isinstance(spec, CollectSpec):
        return PathStep(edge, EdgeDriver.TEXT)
    if isinstance(spec, (AgentSpec, ExtractSpec)):
        return PathStep(edge, EdgeDriver.MODEL)
    if isinstance(spec, (ActSpec, FetchSpec)):
        tool = (
            spec.tool
            if isinstance(spec, ActSpec)
            else next((call.tool for call in spec.calls.values() if not call.optional), None)
        )
        is_error = label in {"error", "timeout", "failed", "unknown"} or label.startswith(
            BUSINESS_ERROR_PREFIX
        )
        return PathStep(
            edge, EdgeDriver.TOOL_ERROR if is_error else EdgeDriver.TOOL_RESULT, tool=tool
        )
    return PathStep(edge, EdgeDriver.GUARD)
