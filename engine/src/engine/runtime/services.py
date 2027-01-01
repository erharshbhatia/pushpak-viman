"""What the walker hands to node executors besides the traversal: expression engine, template
renderer, slot extractor, and the per-visit tool and model scopes bootstrap wires in."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from engine.domain.case import CaseId
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.placement import PlacedAnswer
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn, TurnId
from engine.expr.port import ExpressionEngine
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.nodes.ports import NodeModels, ScopedToolGateway, SlotExtractor, TemplateRenderer


class WakeTrigger(StrEnum):
    """Why a traversal woke."""

    START = "START"
    TURN = "TURN"
    SIGNAL = "SIGNAL"
    TIMER = "TIMER"
    RECOVERY = "RECOVERY"
    CANCEL = "CANCEL"


@dataclass(frozen=True, slots=True, kw_only=True)
class VisitScope:
    """Identifies one visit, for tool and model scopes (audit rows link to it)."""

    traversal_id: TraversalId
    visit_seq: int
    graph: CompiledGraph
    node: CompiledNode
    case_id: CaseId | None = None
    turn_id: TurnId | None = None
    conversation_id: ConversationId | None = None
    contact: ContactInfo | None = field(default=None, repr=False)
    caller_address: str | None = field(default=None, repr=False)
    turn_session_id: str | None = None
    allow_prefetch_data: bool = True
    prefetch_max_ages: Mapping[str, float] = field(default_factory=dict)


type ToolScopeFactory = Callable[[VisitScope], ScopedToolGateway]
"""Builds the gateway narrowed to the node's declared tools."""
type ModelScopeFactory = Callable[[VisitScope], NodeModels]
"""Builds model access for the visit."""


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeServices:
    expressions: ExpressionEngine
    renderer: TemplateRenderer
    extractor: SlotExtractor
    tool_scope: ToolScopeFactory | None = None
    model_scope: ModelScopeFactory | None = None
    language: str = "en"
    channel: str = "default"


@dataclass(frozen=True, slots=True, kw_only=True)
class WakeContext:
    """One wake of a traversal: why it woke, when, and the turn that woke it (if any)."""

    trigger: WakeTrigger
    started_at: datetime
    turn: Turn | None = None
    conversation: Value | Unknown = UNKNOWN
    contact: ContactInfo | None = field(default=None, repr=False)
    caller_address: str | None = field(default=None, repr=False)
    turn_session_id: str | None = None
    """The channel platform's session of the wake's turn."""
    placed: Mapping[str, PlacedAnswer] = field(default_factory=dict, repr=False)
    """Answers placed on the run's objective, by question key."""
