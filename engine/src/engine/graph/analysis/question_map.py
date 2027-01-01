"""The workflow map: every question a root graph and its pinned subgraphs can ask.

Pure and static: built from compiled specs only, never from a run. A question is a node
whose spec asks (`ASKS_QUESTION`): a `COLLECT` with its slot type and pattern, or a `CHOOSE`
with fixed `choices`. The placement reading sees the mapped questions; code checks its
proposals against them. A question the engine must never answer for the customer is left
out and recorded in `excluded` (audit only, never shown to a model):

- confirmations (`CONFIRM`, and any question node other than `COLLECT`/`CHOOSE`), and an
  approval in the shape of a choice (`approves`): a `CHOOSE` one of whose
  options hands the chat to a person before any further question, or reaches a write (`ACT`)
  or a confirmation of one before any further question while another option does not.
  Judged from the graph's structure only, never from the words of a label: "No power" is a
  detail the model may place, an option that commits a write is not;
- questions on a gated write's path: the slot is read by an `ACT` with
  `requires_confirmation`, or the node lies after a write-gating confirmation's `yes`;
- secret or approval slots (a slot or save-as name made of a sensitive word: one-time
  codes, secrets, passwords, PINs, consent);
- slots enterprise data fills: declared with source `ENTERPRISE`, or written by a `FETCH`,
  `ACT` or `SUBGRAPH` of the same graph;
- a `CHOOSE` whose options come from data (`options`) rather than fixed `choices`, unless
  the ids can be listed statically (`listed_choices`).

The map also lists, apart from its questions (`values`), the value reading's inputs
(`graph.analysis.message_values`): a `SET` assignment to a `CUSTOMER` slot that reads the message
and has a pattern (its own, or that of a `COLLECT` saving the same slot). Keyed `<graph id>/<node
id>#<slot>`, typed by the slot's declaration; never sign-in, one-time code, consent or confirmation
slots (`excluded_slot`), a slot a write needing confirmation reads, or a gated write's path. The
placement reading never sees them.

A question is `early` when the root can reach it from its entry without passing a boundary:
an excluded question (sign-in codes, confirmations, options from data, a gated write's path),
an `ACT` with `requires_confirmation`, or a subgraph call that meets one. The placement
reading sends early questions in full and later ones in brief (`conversation.placement`).

Published graph versions are immutable, so a map is cached by the root's
ref and its pinned subgraph refs and never goes stale.
"""

import re
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from engine.domain.facts import FactSource
from engine.graph.analysis.algorithms import reachable
from engine.graph.analysis.confirmation import CONFIRMED_LABEL, confirmation_gates_write
from engine.graph.analysis.message_values import excluded_slot, message_value_key, message_values
from engine.graph.compiled import CompiledGraph, CompiledNode, CompiledResponse, GraphRef
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.branch import DEFAULT as SWITCH_DEFAULT
from engine.graph.spec.nodes.branch import BranchSpec
from engine.graph.spec.nodes.choose import ChooseSpec
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.fetch import FetchSpec
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.graph.spec.nodes.subgraph import SubgraphSpec

SENSITIVE_WORDS = frozenset({"otp", "secret", "password", "passcode", "pin", "consent"})
"""Name parts that mark a slot the engine never fills from a message (generic words)."""

CHOICE_EDGE = "choice."
NEXT_EDGE = "next"
MAX_PROMPT = 240
DEFAULT_LANGUAGE = "en"
DEFAULT_CHANNEL = "default"


class ExclusionReason(StrEnum):
    CONFIRMATION = "CONFIRMATION"
    GATED_WRITE = "GATED_WRITE"
    SENSITIVE = "SENSITIVE"
    ENTERPRISE = "ENTERPRISE"
    LIVE_OPTIONS = "LIVE_OPTIONS"


@dataclass(frozen=True, slots=True)
class MapOption:
    id: str
    label: str
    leads_to: str = ""
    """The node the option's own edge (`choice.<id>`) leads to; empty when it shares the
    node's `next`."""


@dataclass(frozen=True, slots=True)
class MapQuestion:
    key: str
    """`<graph id>/<node id>`: how a placed answer names the question it answers."""
    graph: GraphRef
    node_id: str
    node_type: str
    prompt: str
    """The prompt's template source, with template logic dropped and each value shown as
    `…` (not rendered: no run data), at most `MAX_PROMPT` characters."""
    options: tuple[MapOption, ...] = ()
    slot_type: str | None = None
    slot_pattern: str | None = None
    save_as: str = ""
    early: bool = False
    """Reachable from the root's entry before any boundary (module docstring)."""
    reach: int = 0
    """Order in which a walk from the root's entry, through boundaries and into subgraph
    calls, first meets the question (nearer first); unreached questions come last."""
    branch: bool = False
    """A menu whose options lead to different parts of the workflow (an option has its own
    edge, or the answer goes straight to a `BRANCH`): a place a jump may land and
    whose labels name what the workflow covers."""
    slot: str = ""
    """A value input's `ctx` slot; empty for a question."""
    pii: bool = False
    describe: str | None = None
    """The slot's `describe` (what it holds), when declared: a value input's, or a
    question's `save_as` slot."""
    customer: bool = False
    """The question saves to a slot declared with source `CUSTOMER`: what it saves is a value
    the customer gave, remembered for later workflows of the conversation."""

    @property
    def free_text(self) -> bool:
        """A `COLLECT` with no pattern: a placed value is offered keep-or-change, never
        skipped silently."""
        return self.node_type == CollectSpec.NODE_TYPE and self.slot_pattern is None

    def option(self, option_id: str) -> MapOption | None:
        return next((o for o in self.options if o.id == option_id), None)


@dataclass(frozen=True, slots=True)
class Exclusion:
    key: str
    reason: ExclusionReason


@dataclass(frozen=True, slots=True)
class WorkflowMap:
    root: GraphRef
    questions: tuple[MapQuestion, ...] = ()
    excluded: tuple[Exclusion, ...] = ()
    menus: frozenset[str] = frozenset()
    """Keys of every branch menu (`is_branch_menu`), mapped or excluded: a jump lands only
    on one of these."""
    parts: tuple[str, ...] = ()
    """Titles of the subgraphs the root reaches, nearest first."""
    values: tuple[MapQuestion, ...] = ()
    """The value reading's inputs (module docstring); never among `questions`."""
    then: tuple[tuple[str, str, str], ...] = ()
    """(menu key, option id, prompt) per option of a branch menu whose route can be read
    statically: the prompt of the next question that option leads to in the menu's graph. Options
    from data are included when a `BRANCH` names them as literals."""

    def then_of(self, key: str) -> dict[str, str]:
        """Per option id of menu `key`, the prompt of the question it leads to next."""
        return {option: prompt for k, option, prompt in self.then if k == key}

    def question(self, key: str) -> MapQuestion | None:
        return next((q for q in self.questions if q.key == key), None)

    def jump_target(self, key: str) -> bool:
        """A menu a jump may land on: a branch menu that is mapped, or excluded only because
        its options come from data (they were shown when the run asked it)."""
        if key not in self.menus:
            return False
        reasons = {e.reason for e in self.excluded if e.key == key}
        return reasons <= {ExclusionReason.LIVE_OPTIONS}

    def covers(self, limit: int, *, common: frozenset[str] = frozenset()) -> tuple[str, ...]:
        """What the workflow covers, for routing: the option labels of its
        nearest branch menu, then the titles of the parts it reaches (but `common` ones, parts
        every kind of request shares such as sign-in), then the labels of its other branch
        menus; distinct, at most `limit`. Generic: every word comes from the graphs."""
        menus = [q for q in sorted(self.questions, key=lambda q: q.reach) if q.branch]
        first = [o.label for o in menus[0].options] if menus else []
        rest = [o.label for q in menus[1:] for o in q.options]
        parts = [p for p in self.parts if p not in common]
        found: list[str] = []
        for label in (*first, *parts, *rest):
            text = " ".join(label.split())
            if text and text.casefold() not in {f.casefold() for f in found}:
                found.append(text)
        return tuple(found[:limit])


type LabelRenderer = Callable[[CompiledResponse, str], str | None]
"""Renders a fixed choice's label response with `item` set to the choice; None on failure."""


def question_key(graph_id: str, node_id: str) -> str:
    return f"{graph_id}/{node_id}"


def build_workflow_map(
    root: CompiledGraph,
    subgraphs: Mapping[GraphRef, CompiledGraph],
    *,
    label: LabelRenderer | None = None,
) -> WorkflowMap:
    """The questions of `root` and every subgraph it reaches through `subgraphs` (each graph
    once, whatever the number of calls or cycles), in graph then node declaration order."""
    questions: list[MapQuestion] = []
    inputs: list[MapQuestion] = []
    excluded: list[Exclusion] = []
    menus: set[str] = set()
    then: list[tuple[str, str, str]] = []
    seen: set[GraphRef] = set()
    boundaries: dict[GraphRef, set[str]] = {}
    values: dict[GraphRef, dict[str, list[str]]] = {}
    pending = [root]
    while pending:
        graph = pending.pop(0)
        if graph.ref in seen:
            continue
        seen.add(graph.ref)
        gated = _gated_nodes(graph)
        confirmed_reads = _confirmed_act_reads(graph)
        fed = _enterprise_slots(graph)
        stops = boundaries.setdefault(graph.ref, set())
        for node in graph.nodes.values():
            if isinstance(node.spec, ActSpec) and node.spec.requires_confirmation:
                stops.add(node.id)
            child = _child(node, subgraphs)
            if child is not None:
                pending.append(child)
            for found in _message_values(graph, node, gated, confirmed_reads):
                inputs.append(found)
                values.setdefault(graph.ref, {}).setdefault(node.id, []).append(found.key)
            if not node.spec.ASKS_QUESTION:
                continue
            key = question_key(graph.id, node.id)
            if is_branch_menu(graph, node):
                menus.add(key)
                then.extend((key, o, p) for o, p in option_paths(graph, node).items())
            reason = _exclusion(node, gated, confirmed_reads, fed)
            if reason is not None:
                excluded.append(Exclusion(key, reason))
                stops.add(node.id)
                continue
            if approves(graph, node, subgraphs):
                # A listed menu from data stays what it was (options from data, a jump may
                # land on it); a fixed one is an approval in the shape of a choice.
                listed = isinstance(node.spec, ChooseSpec) and node.spec.choices is None
                reason = ExclusionReason.LIVE_OPTIONS if listed else ExclusionReason.CONFIRMATION
                excluded.append(Exclusion(key, reason))
                stops.add(node.id)
                continue
            questions.append(_question(graph, node, key, label))
    early = _Walk(subgraphs, boundaries, values).walk(root)[0]
    walk = _Walk(subgraphs, {}, values)
    order = {key: i for i, key in enumerate(walk.walk(root)[0])}
    return WorkflowMap(
        menus=frozenset(menus),
        parts=tuple(
            title
            for ref in walk.called
            if (part := subgraphs.get(ref)) is not None
            and (title := (part.spec.graph.title or "").strip())
        ),
        root=root.ref,
        questions=tuple(
            replace(q, early=q.key in early, reach=order.get(q.key, len(order))) for q in questions
        ),
        values=tuple(
            replace(q, early=q.key in early, reach=order.get(q.key, len(order))) for q in inputs
        ),
        excluded=tuple(excluded),
        then=tuple(then),
    )


MAX_PATH_NODES = 24
"""The most nodes walked from an option to the next question (a bound, not a limit hit by
authored graphs)."""


def option_paths(graph: CompiledGraph, node: CompiledNode) -> dict[str, str]:
    """Per option of a branch menu, the prompt of the next question the option
    leads to inside the menu's graph, when the route can be read without run data: an
    option's own edge, or a `BRANCH` straight after the menu whose guards are equalities of
    the menu's slot with string literals (the first guard that holds wins; a guard of any
    other form stops the reading). Options the route reads no question for are left out."""
    spec = node.spec
    if not isinstance(spec, ChooseSpec):
        return {}
    starts: dict[str, str] = {}
    choices = list(listed_choices(node) or ())
    for label, edge in node.edges.items():
        if label.startswith(CHOICE_EDGE) and edge.targets:
            starts[label[len(CHOICE_EDGE) :]] = edge.targets[0]
    after = node.edges.get(NEXT_EDGE)
    branch = graph.nodes.get(after.targets[0]) if after is not None and after.targets else None
    if branch is not None and branch.node_type == BranchSpec.NODE_TYPE:
        routes = _literal_routes(branch, spec.save_as)
        if routes is not None:
            named, default = routes
            for choice in {*choices, *named}:
                if choice in starts:
                    continue
                target = named.get(choice, default)
                if target:
                    starts[choice] = target
    found: dict[str, str] = {}
    for choice, start in starts.items():
        prompt = _next_prompt(graph, start)
        if prompt:
            found[choice] = prompt
    return found


def _literal_routes(branch: CompiledNode, save_as: str | None) -> tuple[dict[str, str], str] | None:
    """The `BRANCH`'s targets per literal its guards compare the slot with, and the target
    of its first unguarded branch; None when a guard has another form."""
    edge = branch.edges.get(NEXT_EDGE)
    if edge is None or not save_as:
        return None
    slot = re.escape(save_as.strip())
    pattern = re.compile(
        rf"^\s*(?:{slot}\s*==\s*(['\"])(?P<a>[^'\"]*)\1|(['\"])(?P<b>[^'\"]*)\3\s*==\s*{slot})\s*$"
    )
    named: dict[str, str] = {}
    for item in edge.branches:
        if item.guard is None:
            return named, item.target
        match = pattern.match(item.guard.source)
        if match is None:
            return None
        named.setdefault(match.group("a") or match.group("b") or "", item.target)
    return named, ""


def _next_prompt(graph: CompiledGraph, start: str) -> str:
    """The prompt of the nearest question from `start` in the same graph (breadth first,
    not into subgraph calls); empty when there is none within the bound."""
    seen = {start}
    queue = deque([start])
    walked = 0
    while queue and walked < MAX_PATH_NODES:
        node = graph.nodes.get(queue.popleft())
        walked += 1
        if node is None or node.spec.subgraph_ref() is not None:
            continue
        if node.spec.ASKS_QUESTION:
            spec = node.spec
            prompt = getattr(spec, "prompt", None)
            text = _template(graph.responses.get(prompt)) if isinstance(prompt, str) else ""
            return text or (spec.title or "").strip()[:MAX_PROMPT]
        for edge in node.edges.values():
            for target in edge.targets:
                if target not in seen:
                    seen.add(target)
                    queue.append(target)
    return ""


class _Walk:
    """Question keys reachable from a graph's entry before a boundary node, in the order a
    breadth-first walk meets them (a subgraph call's questions where the call is met); a
    subgraph call is passed only when its own walk meets no boundary (conservative: any
    branch counts). With no boundaries: every reachable question, nearer first."""

    def __init__(
        self,
        subgraphs: Mapping[GraphRef, CompiledGraph],
        boundaries: Mapping[GraphRef, set[str]],
        values: Mapping[GraphRef, Mapping[str, list[str]]],
    ) -> None:
        self._subgraphs = subgraphs
        self._boundaries = boundaries
        self._values = values
        self._done: dict[GraphRef, tuple[list[str], bool]] = {}
        self.called: list[GraphRef] = []
        """Subgraphs met, in the order the walk first calls them."""

    def walk(self, graph: CompiledGraph) -> tuple[list[str], bool]:
        found = self._done.get(graph.ref)
        if found is not None:
            return found
        self._done[graph.ref] = ([], False)  # a cycle of calls counts as a boundary
        stops = self._boundaries.get(graph.ref, set())
        keys: list[str] = []
        clear = True
        seen = {graph.entry}
        queue = deque([graph.entry])
        while queue:
            node = graph.nodes.get(queue.popleft())
            if node is None:
                continue
            if node.id in stops:
                clear = False
                continue
            if node.spec.ASKS_QUESTION:
                keys.append(question_key(graph.id, node.id))
            keys.extend(self._values.get(graph.ref, {}).get(node.id, ()))
            child = _child(node, self._subgraphs)
            if child is not None:
                if child.ref not in self.called:
                    self.called.append(child.ref)
                child_keys, child_clear = self.walk(child)
                keys.extend(k for k in child_keys if k not in keys)
                if not child_clear:
                    clear = False
                    continue
            for edge in node.edges.values():
                for target in edge.targets:
                    if target not in seen:
                        seen.add(target)
                        queue.append(target)
        self._done[graph.ref] = (keys, clear)
        return keys, clear


def _exclusion(
    node: CompiledNode,
    gated: set[str],
    confirmed_reads: set[str],
    fed: set[str],
) -> ExclusionReason | None:
    spec = node.spec
    if spec.IS_CONFIRMATION or not isinstance(spec, CollectSpec | ChooseSpec):
        return ExclusionReason.CONFIRMATION
    slot = ctx_slot(spec.save_as)
    if node.id in gated or slot in confirmed_reads:
        return ExclusionReason.GATED_WRITE
    names = [slot, *((spec.slot.name, spec.slot.type) if isinstance(spec, CollectSpec) else ())]
    if any(_sensitive(name) for name in names):
        return ExclusionReason.SENSITIVE
    if slot in fed:
        return ExclusionReason.ENTERPRISE
    listed = listed_choices(node) is not None
    if isinstance(spec, ChooseSpec) and spec.choices is None and not listed:
        return ExclusionReason.LIVE_OPTIONS
    return None


def approves(
    graph: CompiledGraph, node: CompiledNode, subgraphs: Mapping[GraphRef, CompiledGraph]
) -> bool:
    """A `CHOOSE` is an approval in the shape of a choice when one of its
    options hands the chat to a person (`HANDOFF`) before any further question, or when one
    option reaches a write (`ACT`), or a confirmation whose yes leads to a write, before any
    further question and another option does not: consent offered and then confirmed is still
    consent, so the offer itself is asked (an enrolment offer whose yes is then confirmed).
    In this graph or a called subgraph that asks nothing. Options that all lead to the same
    write (a detail it uses, such as the kind of complaint) are not approvals: what the
    customer approves then is asked, or was asked, elsewhere. Structure only, never label
    words."""
    if not isinstance(node.spec, ChooseSpec):
        return False
    choices = listed_choices(node)
    if not choices:
        return False
    after = node.edges.get(NEXT_EDGE)
    writes: set[bool] = set()
    for choice in choices:
        edge = node.edges.get(f"{CHOICE_EDGE}{choice}") or after
        targets = _switched(graph, node, choice, edge.targets if edge is not None else ())
        if _reaches(graph, targets, subgraphs, _hands_over):
            return True
        writes.add(_reaches(graph, targets, subgraphs, _commits))
    return writes == {True, False}


def _reaches(
    graph: CompiledGraph,
    starts: Sequence[str],
    subgraphs: Mapping[GraphRef, CompiledGraph],
    hit: Callable[[CompiledGraph, str], bool],
    seen: set[tuple[GraphRef, str]] | None = None,
) -> bool:
    """A node `hit` accepts is reachable from `starts` before any other question. A called subgraph
    that asks something is a question (the customer gets another say there); one that asks
    nothing is walked from its entry, then its caller's edges."""
    seen = set() if seen is None else seen
    queue = deque(t for t in starts if t in graph.nodes)
    while queue:
        nid = queue.popleft()
        if (graph.ref, nid) in seen:
            continue
        seen.add((graph.ref, nid))
        current = graph.nodes[nid]
        if hit(graph, nid):
            return True
        if current.spec.ASKS_QUESTION:
            continue
        child = _child(current, subgraphs)
        if child is not None:
            if any(n.spec.ASKS_QUESTION for n in child.nodes.values()):
                continue
            if _reaches(child, (child.entry,), subgraphs, hit, seen):
                return True
        queue.extend(t for t in current.successors() if t in graph.nodes)
    return False


def _switched(
    graph: CompiledGraph, node: CompiledNode, choice: str, targets: Sequence[str]
) -> Sequence[str]:
    """Where `choice` goes when the menu's one edge leads to a `BRANCH` that switches on the
    value the menu saves: that switch's edge for the choice, else its default."""
    if len(targets) != 1 or targets[0] not in graph.nodes:
        return targets
    branch = graph.nodes[targets[0]]
    saves = getattr(node.spec, "save_as", None)
    if not isinstance(branch.spec, BranchSpec) or branch.spec.switch is None or not saves:
        return targets
    if str(branch.spec.switch).strip() != str(saves).strip():
        return targets
    edge = branch.edges.get(choice) or branch.edges.get(SWITCH_DEFAULT)
    return edge.targets if edge is not None else targets


def _hands_over(graph: CompiledGraph, node_id: str) -> bool:
    return isinstance(graph.nodes[node_id].spec, HandoffSpec)


def _commits(graph: CompiledGraph, node_id: str) -> bool:
    """A write, or a confirmation whose yes leads to one (an account check is not)."""
    node = graph.nodes[node_id]
    if isinstance(node.spec, ActSpec):
        return True
    return node.spec.IS_CONFIRMATION and confirmation_gates_write(graph, node_id)


def listed_choices(node: CompiledNode) -> tuple[str, ...] | None:
    """The ids a `CHOOSE` can offer, when they can be listed without run data: its fixed
    `choices`, or `options` built only from string literals whose `option_id` is the item
    itself. Which of them a run offers still depends
    on its data; the node checks a placed answer against the live options. None otherwise."""
    spec = node.spec
    if not isinstance(spec, ChooseSpec):
        return None
    if spec.choices is not None:
        return tuple(spec.choices)
    if str(spec.option_id or "").strip() != "item":
        return None
    expr = node.exprs.get("options")
    return expr.analysis.literal_items if expr is not None else None


def _message_values(
    graph: CompiledGraph, node: CompiledNode, gated: set[str], confirmed_reads: set[str]
) -> list[MapQuestion]:
    if node.id in gated:
        return []
    title = (node.spec.title or "").strip()
    return [
        MapQuestion(
            key=message_value_key(question_key(graph.id, node.id), value.slot),
            graph=graph.ref,
            node_id=node.id,
            node_type=node.node_type,
            prompt=title[:MAX_PROMPT],
            slot_type=value.slot_type,
            slot_pattern=value.pattern,
            save_as=f"ctx.{value.slot}",
            slot=value.slot,
            pii=value.pii,
            describe=value.describe,
        )
        for value in message_values(graph, node.id)
        if value.pattern is not None
        and value.slot not in confirmed_reads
        and not excluded_slot(value.slot)
    ]


def _sensitive(name: str) -> bool:
    return any(part in SENSITIVE_WORDS for part in re.split(r"[^a-z0-9]+", name.lower()))


def _gated_nodes(graph: CompiledGraph) -> set[str]:
    """Nodes after the `yes` of a confirmation that gates a write."""
    adjacency = {
        nid: [t for edge in node.edges.values() for t in edge.targets if t in graph.nodes]
        for nid, node in graph.nodes.items()
    }
    gated: set[str] = set()
    for nid, node in graph.nodes.items():
        if not node.spec.IS_CONFIRMATION or not confirmation_gates_write(graph, nid):
            continue
        edge = node.edges.get(CONFIRMED_LABEL)
        if edge is not None:
            gated |= reachable(adjacency, [t for t in edge.targets if t in graph.nodes])
    return gated


def _confirmed_act_reads(graph: CompiledGraph) -> set[str]:
    """`ctx` slots an `ACT` with `requires_confirmation` reads in its input."""
    reads: set[str] = set()
    for node in graph.nodes.values():
        spec = node.spec
        if isinstance(spec, ActSpec) and spec.requires_confirmation:
            for source in spec.input.values():
                reads |= set(re.findall(r"\bctx\.([A-Za-z_][A-Za-z0-9_]*)", str(source)))
    return reads


def _enterprise_slots(graph: CompiledGraph) -> set[str]:
    declared = {
        name for name, slot in graph.spec.context.items() if slot.source is FactSource.ENTERPRISE
    }
    written = {
        ctx_slot(target)
        for node in graph.nodes.values()
        if isinstance(node.spec, FetchSpec | ActSpec | SubgraphSpec)
        for _, target in node.spec.write_targets()
        if target.startswith("ctx.")
    }
    return declared | written


def _child(node: CompiledNode, subgraphs: Mapping[GraphRef, CompiledGraph]) -> CompiledGraph | None:
    site = node.spec.subgraph_ref()
    ref = GraphRef.parse(site.ref) if site is not None else None
    return subgraphs.get(ref) if ref is not None else None


def _question(
    graph: CompiledGraph, node: CompiledNode, key: str, label: LabelRenderer | None
) -> MapQuestion:
    spec = node.spec
    assert isinstance(spec, CollectSpec | ChooseSpec)
    prompt = _template(graph.responses.get(spec.prompt))
    declared = graph.spec.context.get(ctx_slot(spec.save_as))
    customer = declared is not None and declared.source is FactSource.CUSTOMER
    if isinstance(spec, CollectSpec):
        return MapQuestion(
            key=key,
            graph=graph.ref,
            node_id=node.id,
            node_type=spec.NODE_TYPE,
            prompt=prompt,
            slot_type=spec.slot.type,
            slot_pattern=spec.slot.pattern,
            save_as=spec.save_as,
            pii=declared is not None and declared.pii,
            describe=declared.describe if declared is not None else None,
            customer=customer,
        )
    label_id = spec.choice_labels if spec.choices is not None else spec.option_label
    labels = graph.responses.get(label_id) if label_id else None
    options = tuple(
        MapOption(id=choice, label=_label(labels, choice, label), leads_to=_leads_to(node, choice))
        for choice in listed_choices(node) or ()
    )
    return MapQuestion(
        key=key,
        graph=graph.ref,
        node_id=node.id,
        node_type=spec.NODE_TYPE,
        prompt=prompt,
        options=options,
        save_as=spec.save_as,
        branch=is_branch_menu(graph, node),
        customer=customer,
    )


def _leads_to(node: CompiledNode, choice: str) -> str:
    edge = node.edges.get(f"{CHOICE_EDGE}{choice}")
    return edge.targets[0] if edge is not None and edge.targets else ""


def is_branch_menu(graph: CompiledGraph, node: CompiledNode) -> bool:
    """A `CHOOSE` whose options lead to different parts: one option has its own edge, or
    the answer goes straight to a `BRANCH` node (which routes on it)."""
    if not isinstance(node.spec, ChooseSpec):
        return False
    if any(label.startswith(CHOICE_EDGE) for label in node.edges):
        return True
    after = node.edges.get(NEXT_EDGE)
    targets = after.targets if after is not None else ()
    return any(
        (target := graph.nodes.get(t)) is not None and target.node_type == BranchSpec.NODE_TYPE
        for t in targets
    )


def _label(response: CompiledResponse | None, choice: str, label: LabelRenderer | None) -> str:
    if response is None or label is None:
        return choice
    rendered = label(response, choice)
    return rendered.strip() if rendered and rendered.strip() else choice


def _template(response: CompiledResponse | None) -> str:
    if response is None:
        return ""
    texts = response.spec.text or response.spec.fallback or {}
    channels = texts.get(DEFAULT_LANGUAGE) or next(iter(texts.values()), {})
    source = channels.get(DEFAULT_CHANNEL) or next(iter(channels.values()), "")
    plain = re.sub(r"\{\{.*?\}\}", "…", re.sub(r"\{%.*?%\}|\{#.*?#\}", " ", source, flags=re.S))
    return " ".join(plain.split())[:MAX_PROMPT]


class WorkflowMapCache:
    """Maps by (root ref, pinned subgraph refs); bounded, least recently used dropped."""

    def __init__(self, size: int = 128) -> None:
        self._size = size
        self._maps: OrderedDict[tuple[GraphRef, tuple[GraphRef, ...]], WorkflowMap] = OrderedDict()

    def get(
        self,
        root: CompiledGraph,
        subgraphs: Mapping[GraphRef, CompiledGraph],
        *,
        label: LabelRenderer | None = None,
    ) -> WorkflowMap:
        key = (root.ref, tuple(sorted(subgraphs, key=str)))
        found = self._maps.get(key)
        if found is not None:
            self._maps.move_to_end(key)
            return found
        built = build_workflow_map(root, subgraphs, label=label)
        self._maps[key] = built
        if len(self._maps) > self._size:
            self._maps.popitem(last=False)
        return built
