"""The workflow map: every question a root graph and its pinned subgraphs
ask, with the questions the engine never answers for the customer left out."""

from engine.graph.analysis.question_map import (
    ExclusionReason,
    WorkflowMapCache,
    build_workflow_map,
)
from engine.graph.compiled import CompiledResponse
from tests.nodes.support import compile_graph

ROOT = compile_graph(
    """
graph: {id: root, version: 1, kind: ROOT, title: Root}
intents:
  - {id: root, description: Root, examples: {en: ["root"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: done}
context:
  kind: {type: "enum[A, B]", source: CUSTOMER}
  ref: {type: string, source: CUSTOMER}
  note: {type: string, source: CUSTOMER}
  code: {type: string, source: CUSTOMER}
  otp: {type: string, source: CUSTOMER}
  item: {type: string, source: ENTERPRISE}
  items: {type: "list<string>", source: ENTERPRISE}
  picked: {type: string, source: CUSTOMER}
  order: {type: string, source: COMPUTED}
  amount: {type: string, source: CUSTOMER}
entry: pick_kind
nodes:
  pick_kind:
    type: CHOOSE
    prompt: ask_kind
    choices: [A, B]
    choice_labels: kind_label
    save_as: ctx.kind
    edges: {next: ask_ref}
  ask_ref:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    edges: {next: ask_note, exhausted: done}
  ask_note:
    type: COLLECT
    prompt: ask_ref
    slot: {name: note, type: string}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: ask_code, exhausted: done}
  ask_code:
    type: COLLECT
    prompt: ask_ref
    slot: {name: otp, type: string}
    max_attempts: 2
    save_as: ctx.otp
    edges: {next: load, exhausted: done}
  load:
    type: FETCH
    calls:
      item: {tool: items.get, input: {id: ctx.ref}, save_as: ctx.item}
    deadline: 3s
    edges: {next: pick_item, error: done}
  pick_item:
    type: CHOOSE
    prompt: ask_kind
    options: ctx.items
    option_id: "item"
    option_label: item_label
    save_as: ctx.picked
    edges: {next: ask_amount}
  ask_amount:
    type: COLLECT
    prompt: ask_ref
    slot: {name: amount, type: string}
    max_attempts: 2
    save_as: ctx.amount
    edges: {next: sure, exhausted: done}
  sure:
    type: CONFIRM
    prompt: ask_ref
    edges: {"yes": order, "no": done}
  order:
    type: ACT
    tool: orders.create
    requires_confirmation: true
    input: {amount: ctx.amount}
    idempotency_key: "'o:' + ctx.ref"
    save_as: ctx.order
    timeout: 5s
    edges: {confirmed: inner, failed: done, unknown: done}
  inner:
    type: SUBGRAPH
    graph: sub@1
    save_as: ctx.code
    edges: {DONE: done}
  done: {type: COMPLETE, outcome: DONE}
responses:
  ask_kind: {mode: TEMPLATE, text: {en: {default: "Which kind?"}}}
  ask_ref: {mode: TEMPLATE, text: {en: {default: "Your reference?"}}}
  kind_label: {mode: TEMPLATE, text: {en: {default: "Kind {{ item }}"}}}
  item_label: {mode: TEMPLATE, text: {en: {default: "{{ item }}"}}}
"""
)

SUB = compile_graph(
    """
graph: {id: sub, version: 1, kind: SUBGRAPH, title: Sub}
interface:
  outcomes: [DONE]
context:
  when: {type: "enum[NOW, LATER]", source: CUSTOMER}
entry: pick_when
nodes:
  pick_when:
    type: CHOOSE
    prompt: ask
    choices: [NOW, LATER]
    save_as: ctx.when
    edges: {next: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "When?"}}}
"""
)


def _label(response: CompiledResponse, choice: str) -> str:
    return f"Kind {choice}" if response.id == "kind_label" else choice


def test_the_map_lists_answerable_questions_of_the_root_and_its_subgraphs() -> None:
    workflow = build_workflow_map(ROOT, {SUB.ref: SUB}, label=_label)

    assert [q.key for q in workflow.questions] == [
        "root/pick_kind",
        "root/ask_ref",
        "root/ask_note",
        "sub/pick_when",
    ]
    kind = workflow.question("root/pick_kind")
    assert kind is not None
    assert kind.prompt == "Which kind?"
    assert [(o.id, o.label) for o in kind.options] == [("A", "Kind A"), ("B", "Kind B")]
    ref = workflow.question("root/ask_ref")
    assert ref is not None
    assert ref.slot_pattern == "\\d{4}"
    assert not ref.free_text
    note = workflow.question("root/ask_note")
    assert note is not None
    assert note.free_text


def test_never_answered_questions_are_excluded_with_their_reason() -> None:
    workflow = build_workflow_map(ROOT, {SUB.ref: SUB})

    assert {e.key: e.reason for e in workflow.excluded} == {
        "root/ask_code": ExclusionReason.SENSITIVE,
        "root/pick_item": ExclusionReason.LIVE_OPTIONS,
        "root/ask_amount": ExclusionReason.GATED_WRITE,
        "root/sure": ExclusionReason.CONFIRMATION,
    }


def test_an_enterprise_slot_is_excluded() -> None:
    graph = compile_graph(
        """
graph: {id: e, version: 1, kind: ROOT, title: E}
intents:
  - {id: e, description: E, examples: {en: ["e"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: end}
context:
  acct: {type: string, source: ENTERPRISE}
entry: ask
nodes:
  ask:
    type: COLLECT
    prompt: ask
    slot: {name: acct, type: string}
    max_attempts: 2
    save_as: ctx.acct
    edges: {next: end, exhausted: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which?"}}}
"""
    )
    workflow = build_workflow_map(graph, {})
    assert not workflow.questions
    assert [e.reason for e in workflow.excluded] == [ExclusionReason.ENTERPRISE]


def test_an_unloaded_subgraph_is_left_out_and_labels_default_to_ids() -> None:
    workflow = build_workflow_map(ROOT, {})
    assert "sub/pick_when" not in [q.key for q in workflow.questions]
    kind = workflow.question("root/pick_kind")
    assert kind is not None
    assert [o.label for o in kind.options] == ["A", "B"]


def test_the_cache_builds_a_map_once_per_root_and_subgraph_versions() -> None:
    cache = WorkflowMapCache(size=1)
    first = cache.get(ROOT, {SUB.ref: SUB})
    assert cache.get(ROOT, {SUB.ref: SUB}) is first
    assert cache.get(ROOT, {}) is not first


APPROVAL = compile_graph(
    """
graph: {id: y, version: 1, kind: ROOT, title: Y}
intents:
  - {id: y, description: Y, examples: {en: ["y"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: end}
context:
  offer: {type: string, source: CUSTOMER}
  size: {type: string, source: CUSTOMER}
  kind: {type: string, source: CUSTOMER}
  order: {type: string, source: COMPUTED}
entry: offer
nodes:
  offer:
    type: CHOOSE
    prompt: ask
    choices: [TAKE_IT, LATER]
    choice_labels: offer_label
    save_as: ctx.offer
    edges: {choice.TAKE_IT: order, next: size}
  order:
    type: ACT
    tool: orders.create
    input: {offer: ctx.offer}
    idempotency_key: "'o:' + ctx.offer"
    save_as: ctx.order
    timeout: 5s
    edges: {confirmed: size, failed: end, unknown: end}
  size:
    type: CHOOSE
    prompt: ask
    choices: [S, L]
    save_as: ctx.size
    edges: {next: kind}
  kind:
    type: CHOOSE
    prompt: ask
    choices: [NO_NETWORK, SLOW]
    choice_labels: kind_label
    save_as: ctx.kind
    edges: {next: raise}
  raise:
    type: ACT
    tool: orders.create
    input: {kind: ctx.kind}
    idempotency_key: "'r:' + ctx.kind"
    save_as: ctx.order
    timeout: 5s
    edges: {confirmed: end, failed: end, unknown: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "{% if ctx.size %}Again: {% endif %}Pick {{ ctx.offer }} now"}}}
  offer_label: {mode: TEMPLATE, text: {en: {default: "x"}}}
  kind_label: {mode: TEMPLATE, text: {en: {default: "x"}}}
"""
)


def label(response: CompiledResponse, choice: str) -> str:
    return {"TAKE_IT": "Take it", "LATER": "Later", "NO_NETWORK": "No network"}.get(choice, "Slow")


def test_a_choice_one_of_whose_options_commits_a_write_is_an_approval() -> None:
    """One option reaches a write before any question, another does not. Judged from the structure: the labels here read neither as a yes nor as a no."""
    workflow = build_workflow_map(APPROVAL, {}, label=label)

    assert {e.key: e.reason for e in workflow.excluded} == {"y/offer": ExclusionReason.CONFIRMATION}


def test_a_detail_whose_options_all_lead_the_same_way_is_mapped_whatever_its_labels() -> None:
    """ "No network" holds the word "no" but is a detail of the write its
    options all lead to: the model may place it from the message."""
    workflow = build_workflow_map(APPROVAL, {}, label=label)

    kind = workflow.question("y/kind")
    assert kind is not None
    assert [o.label for o in kind.options] == ["No network", "Slow"]


def _commit_menu(nodes: str, *, confirmed: bool = False) -> str:
    confirm = "\n    requires_confirmation: true" if confirmed else ""
    return f"""
graph: {{id: c, version: 1, kind: ROOT, title: C}}
intents:
  - {{id: c, description: C, examples: {{en: ["c"]}}}}
defaults: {{prompt_ttl: 24h, on_prompt_expired: end}}
context:
  pick: {{type: string, source: CUSTOMER}}
  check: {{type: string, source: CUSTOMER}}
  order: {{type: string, source: COMPUTED}}
entry: pick
nodes:
{nodes}
  order:
    type: ACT
    tool: orders.create{confirm}
    input: {{item: "'one'"}}
    idempotency_key: "'o'"
    save_as: ctx.order
    timeout: 5s
    edges: {{confirmed: end, failed: end, unknown: end}}
  end: {{type: COMPLETE, outcome: DONE}}
responses:
  ask: {{mode: TEMPLATE, text: {{en: {{default: "Pick one"}}}}}}
"""


def test_an_option_leading_to_the_confirmation_of_a_write_is_an_approval() -> None:
    """Consent offered, then confirmed, is consent; the
    offer itself is asked."""
    graph = compile_graph(
        _commit_menu(
            """  pick:
    type: CHOOSE
    prompt: ask
    choices: [JOIN, SKIP]
    save_as: ctx.pick
    edges: {choice.JOIN: sure, choice.SKIP: end}
  sure:
    type: CONFIRM
    prompt: ask
    edges: {yes: order, no: end}""",
            confirmed=True,
        )
    )

    workflow = build_workflow_map(graph, {})

    assert {e.key: e.reason for e in workflow.excluded} == {
        "c/pick": ExclusionReason.CONFIRMATION,
        "c/sure": ExclusionReason.CONFIRMATION,
    }


def test_an_account_check_after_every_option_does_not_make_a_menu_an_approval() -> None:
    """A confirmation whose yes leads to no write (an account check) is
    not consent, so a detail before it is still placed."""
    graph = compile_graph(
        _commit_menu(
            """  pick:
    type: CHOOSE
    prompt: ask
    choices: [MONTHLY, OTHER]
    save_as: ctx.pick
    edges: {choice.MONTHLY: sure, choice.OTHER: end}
  sure:
    type: CONFIRM
    prompt: ask
    edges: {yes: end, no: end}"""
        )
    )

    workflow = build_workflow_map(graph, {})

    assert workflow.question("c/pick") is not None


def test_a_switch_on_the_menus_own_value_is_followed_per_option() -> None:
    """Options that share one
    edge into a `BRANCH` switching on the saved choice go where the switch sends each; "Pay"
    writes and "Stop" does not, so the menu is an approval."""
    graph = compile_graph(
        _commit_menu(
            """  pick:
    type: CHOOSE
    prompt: ask
    choices: [PAY, STOP]
    save_as: ctx.pick
    edges: {next: route}
  route:
    type: BRANCH
    switch: ctx.pick
    edges: {PAY: order, STOP: end, default: end}"""
        )
    )

    workflow = build_workflow_map(graph, {})

    assert {e.key: e.reason for e in workflow.excluded} == {"c/pick": ExclusionReason.CONFIRMATION}


def test_a_choice_whose_options_all_hand_over_to_a_person_is_an_approval() -> None:
    """A team choice whose every option is a handoff is not a detail."""
    graph = compile_graph(
        """
graph: {id: t, version: 1, kind: ROOT, title: T}
intents:
  - {id: t, description: T, examples: {en: ["t"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: end}
context:
  team: {type: string, source: CUSTOMER}
entry: team
nodes:
  team:
    type: CHOOSE
    prompt: ask
    choices: [ONE, TWO]
    save_as: ctx.team
    edges: {next: person}
  person:
    type: HANDOFF
    queue: support
    reason_codes: "['ASKED']"
    summary: note
    customer_message: note
    sla: 15m
    edges: {release: end, sla_breach: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which team?"}}}
  note: {mode: TEMPLATE, text: {en: {default: "A person will help."}}}
"""
    )

    workflow = build_workflow_map(graph, {})

    assert [e.key for e in workflow.excluded] == ["t/team"]


def test_prompts_drop_logic() -> None:
    workflow = build_workflow_map(APPROVAL, {}, label=label)

    size = workflow.question("y/size")
    assert size is not None
    assert size.prompt == "Again: Pick … now"


def test_questions_before_the_first_boundary_are_early_and_all_are_ordered_by_reach() -> None:
    workflow = build_workflow_map(ROOT, {SUB.ref: SUB})

    early = {q.key: q.early for q in workflow.questions}
    assert early == {
        "root/pick_kind": True,
        "root/ask_ref": True,
        "root/ask_note": True,
        "sub/pick_when": False,  # after the one-time code, the confirmation and the gated ACT
    }
    reach = [q.key for q in sorted(workflow.questions, key=lambda q: q.reach)]
    assert reach == ["root/pick_kind", "root/ask_ref", "root/ask_note", "sub/pick_when"]


BRANCHED = compile_graph(
    """
graph: {id: branched, version: 1, kind: ROOT, title: Branched}
intents:
  - {id: branched, description: Branched, examples: {en: ["branched"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: done}
context:
  kind: {type: "enum[A, B]", source: CUSTOMER}
  code: {type: string, source: CUSTOMER}
entry: pick_kind
nodes:
  pick_kind:
    type: CHOOSE
    prompt: ask
    choices: [A, B]
    choice_labels: kind_label
    save_as: ctx.kind
    edges: {choice.A: inner, next: done}
  inner:
    type: SUBGRAPH
    graph: sub@1
    save_as: ctx.code
    edges: {DONE: done}
  done: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which kind?"}}}
  kind_label: {mode: TEMPLATE, text: {en: {default: "Kind {{ item }}"}}}
"""
)


def test_branch_menus_record_where_options_lead_and_what_the_workflow_covers() -> None:
    """A menu with an option edge is a branch menu (a jump target), and
    covers lists its labels, then the parts reached unless they are common."""
    workflow = build_workflow_map(BRANCHED, {SUB.ref: SUB}, label=_label)
    menu = workflow.question("branched/pick_kind")
    assert menu is not None
    assert menu.branch
    assert [(o.id, o.leads_to) for o in menu.options] == [("A", "inner"), ("B", "")]
    assert workflow.jump_target("branched/pick_kind")
    assert not workflow.jump_target("sub/pick_when")  # its answer goes on to no branch
    assert workflow.parts == ("Sub",)
    assert workflow.covers(12) == ("Kind A", "Kind B", "Sub")
    assert workflow.covers(12, common=frozenset({"Sub"})) == ("Kind A", "Kind B")
    assert workflow.covers(1) == ("Kind A",)


def test_a_menu_with_options_from_data_is_a_jump_target_only_if_it_branches() -> None:
    workflow = build_workflow_map(ROOT, {SUB.ref: SUB}, label=_label)
    assert not workflow.jump_target("root/pick_item")  # its answer goes to a question


VALUES_SOURCE = """
graph: {id: vals, version: 1, kind: ROOT, title: Vals}
intents:
  - {id: vals, description: Vals, examples: {en: ["vals"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: done}
context:
  ref: {type: string, source: CUSTOMER, pii: true}
  code: {type: string, source: CUSTOMER}
  secret_pin: {type: string, source: CUSTOMER}
  fed: {type: string, source: ENTERPRISE}
  count: {type: int, source: COMPUTED}
entry: read
nodes:
  read:
    type: SET
    title: Read what the message gives
    set:
      ctx.ref: "has(turn.text) ? turn.text : ''"
      ctx.code: "'x'"
      ctx.secret_pin: "turn.text"
      ctx.fed: "turn.text"
      ctx.count: "0"
    edges: {next: ask_ref}
  ask_ref:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    edges: {next: done, exhausted: done}
  done: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which?"}}}
"""
VALUES = compile_graph(VALUES_SOURCE)


def test_a_set_reading_the_message_into_a_patterned_customer_slot_is_a_value_input() -> None:
    """Value inputs are listed apart from the questions; never a literal
    code, a sensitive slot, an enterprise slot, or a slot without a pattern."""
    workflow = build_workflow_map(VALUES, {})
    assert [q.key for q in workflow.values] == ["vals/read#ref"]
    (value,) = workflow.values
    assert value.slot_pattern == "\\d{4}"  # borrowed from the question saving the slot
    assert value.pii
    assert value.early
    assert workflow.question("vals/ask_ref") is not None
    assert workflow.question("vals/read#ref") is None


def test_a_value_input_needs_a_pattern_and_a_slot_that_is_not_sign_in() -> None:
    unpatterned = VALUES_SOURCE.replace(', pattern: "\\\\d{4}"', "")
    assert unpatterned != VALUES_SOURCE
    assert build_workflow_map(compile_graph(unpatterned), {}).values == ()
    sign_in = VALUES_SOURCE.replace("ref", "login_ref")
    assert build_workflow_map(compile_graph(sign_in), {}).values == ()


LISTED = compile_graph(
    """
graph: {id: listed, version: 1, kind: ROOT, title: Listed}
intents:
  - {id: listed, description: Listed, examples: {en: ["listed"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: done}
context:
  more: {type: int, source: CUSTOMER}
  picked: {type: string, source: CUSTOMER}
  other: {type: string, source: CUSTOMER}
  answer: {type: string, source: CUSTOMER}
  items: {type: "list<string>", source: ENTERPRISE}
entry: pick_listed
nodes:
  pick_listed:
    type: CHOOSE
    prompt: ask
    options: "(ctx.more > 0 ? ['MORE'] : []) + ['A', 'B'].filter(c, c != 'B' || ctx.more > 1)"
    option_id: item
    option_label: label
    save_as: ctx.picked
    edges: {next: pick_data}
  pick_data:
    type: CHOOSE
    prompt: ask
    options: "['A'] + ctx.items"
    option_id: item
    option_label: label
    save_as: ctx.other
    edges: {next: pick_offer}
  pick_offer:
    type: CHOOSE
    prompt: ask
    options: "['DETAILS', 'yes']"
    option_id: item
    option_label: label
    save_as: ctx.answer
    edges: {next: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which?"}}}
  label: {mode: TEMPLATE, text: {en: {default: "{{ item }}"}}}
"""
)


def test_a_menu_built_from_literals_is_mapped() -> None:
    """Ids listable without run data; data lists stay out. A listed menu with a
    "yes" option is mapped when no option commits anything."""
    on = build_workflow_map(LISTED, {})
    listed = on.question("listed/pick_listed")
    assert listed is not None
    assert [o.id for o in listed.options] == ["MORE", "A", "B"]
    assert {e.key: e.reason for e in on.excluded} == {
        "listed/pick_data": ExclusionReason.LIVE_OPTIONS,
    }
    assert on.question("listed/pick_offer") is not None
    assert on.jump_target("listed/pick_offer") is False  # not a branch menu


ROUTED = compile_graph(
    """
graph: {id: routed, version: 1, kind: ROOT, title: Routed}
intents:
  - {id: routed, description: Routed, examples: {en: ["routed"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: done}
context:
  mode: {type: string, source: CUSTOMER}
  which: {type: string, source: CUSTOMER}
  year: {type: string, source: CUSTOMER}
entry: pick_mode
nodes:
  pick_mode:
    type: CHOOSE
    prompt: ask
    options: "['NOW', 'EARLIER', 'YEAR']"
    option_id: item
    option_label: lbl
    save_as: ctx.mode
    edges: {next: route}
  route:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.mode == 'NOW'", to: done}
        - {when: "'EARLIER' == ctx.mode", to: prepare}
        - {to: ask_year}
  prepare:
    type: SET
    set: {ctx.which: "''"}
    edges: {next: ask_which}
  ask_which:
    type: COLLECT
    prompt: which
    slot: {name: which, type: string}
    max_attempts: 2
    save_as: ctx.which
    edges: {next: done, exhausted: done}
  ask_year:
    type: COLLECT
    prompt: year
    slot: {name: year, type: string}
    max_attempts: 2
    save_as: ctx.year
    edges: {next: done, exhausted: done}
  done: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which mode?"}}}
  which: {mode: TEMPLATE, text: {en: {default: "Which one earlier?"}}}
  year: {mode: TEMPLATE, text: {en: {default: "Which year?"}}}
  lbl: {mode: TEMPLATE, text: {en: {default: "{{ item }}"}}}
"""
)


def test_each_option_of_a_branch_menu_records_the_question_it_leads_to() -> None:
    """A `BRANCH` on literal values of the menu's slot is read per option (first
    guard that holds wins; the unguarded branch takes the rest); an option leading to no
    question has none."""
    workflow = build_workflow_map(ROUTED, {})
    assert workflow.then_of("routed/pick_mode") == {
        "EARLIER": "Which one earlier?",
        "YEAR": "Which year?",
    }
    assert build_workflow_map(BRANCHED, {SUB.ref: SUB}).then_of("sub/pick_when") == {}


def test_a_guard_of_another_form_stops_the_reading_of_option_routes() -> None:
    from engine.graph.analysis.question_map import option_paths

    other = compile_graph(_routed_with("size(ctx.mode) > 3"))
    assert option_paths(other, other.nodes["pick_mode"]) == {}


def _routed_with(guard: str) -> str:
    return f"""
graph: {{id: routed2, version: 1, kind: ROOT, title: Routed}}
intents:
  - {{id: routed2, description: Routed, examples: {{en: ["routed"]}}}}
defaults: {{prompt_ttl: 24h, on_prompt_expired: done}}
context:
  mode: {{type: string, source: CUSTOMER}}
  year: {{type: string, source: CUSTOMER}}
entry: pick_mode
nodes:
  pick_mode:
    type: CHOOSE
    prompt: ask
    options: "['NOW', 'YEAR']"
    option_id: item
    option_label: lbl
    save_as: ctx.mode
    edges: {{next: route}}
  route:
    type: BRANCH
    edges:
      next:
        - {{when: "{guard}", to: done}}
        - {{to: ask_year}}
  ask_year:
    type: COLLECT
    prompt: year
    slot: {{name: year, type: string}}
    max_attempts: 2
    save_as: ctx.year
    edges: {{next: done, exhausted: done}}
  done: {{type: COMPLETE, outcome: DONE}}
responses:
  ask: {{mode: TEMPLATE, text: {{en: {{default: "Which mode?"}}}}}}
  year: {{mode: TEMPLATE, text: {{en: {{default: "Which year?"}}}}}}
  lbl: {{mode: TEMPLATE, text: {{en: {{default: "{{{{ item }}}}"}}}}}}
"""
