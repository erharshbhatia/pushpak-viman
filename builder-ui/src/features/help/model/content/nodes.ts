/**
 * Node types (graph-format §6): an overview topic (anatomy and the fields every node has) and
 * one topic per type. The type list is `NODE_TYPES` (entities/flow), so the record below fails
 * the typecheck when a type has no help; a unit test also checks it against the engine's
 * catalog (tests/fixtures/catalog.json): every type, every schema field, every edge label.
 * The one-line summary is `NODE_SUMMARIES`, which the node editors show too, so they agree.
 */

import { friendlyOf, NODE_SUMMARIES, NODE_TYPES, type NodeTypeName } from "@/entities/flow"

import { edgeAnchor, nodeTopic } from "../../lib/refs"
import {
  code,
  entry,
  example,
  field,
  list,
  mistakes,
  note,
  p,
  table,
  type Block,
  type HelpEntry,
  type HelpTopic,
  type Mistake,
} from "../types"

interface NodeHelp {
  /** Longer than the editor's summary: when to use it and what it does at run time. */
  purpose: string[]
  /** Config field (dotted for nested: `slot.validate`) → what it means and how to set it. */
  fields: Record<string, string>
  /** Edge label (or `prefix` for dotted labels) → when that edge is followed. */
  edges: Record<string, string>
  /** How the edges of this type work, above the per-label list. */
  edgesNote?: string
  example: Block
  mistakes: Mistake[]
}

const PROMPT =
  "The response the question shows (Settings → Responses). It is rendered again on every re-ask, so it must not read `REALTIME` slots."
const PROMPT_TTL =
  "How long the question waits for an answer; overrides `defaults.prompt_ttl`. On expiry the node follows its `timeout` edge if it has one; otherwise the root graph's `on_prompt_expired` node takes over."
const SAVE_AS =
  "The ctx slot the result is saved to (`ctx.<slot>`), declared under Settings → Context."

/** Each node type's guide text: what it is for, its fields and its edges. */
export const NODE_HELP: Record<NodeTypeName, NodeHelp> = {
  ACT: {
    purpose: [
      "The only node that writes to an enterprise system. It runs the write through the ACT protocol: the intent is recorded before the call, the idempotency key guarantees the same write never happens twice, and an unclear outcome is reconciled rather than retried under a new key.",
      "Use it after the customer has confirmed (a `CONFIRM` on the way) whenever the write has consequences.",
    ],
    fields: {
      save_reply_message_as:
        "Optional: a personal-data slot that keeps the reply text the connector gives with `failed` or `unknown` (cleared when it gives none).",
      tool: "A write tool (`WRITE_*` class) from a declared connector or the engine. Read tools are refused (V008).",
      input:
        "Tool input name → CEL expression. Keys are suggested from the tool's schema; string literals need quotes (`\"'TEXT'\"`). An input that is `UNKNOWN` is left out of the request.",
      idempotency_key:
        "A CEL expression that identifies this write. The same key never writes twice (it returns the stored outcome), also across traversals. If it evaluates to `UNKNOWN` the write is not attempted (`failed`). Include what makes the write unique, e.g. `traversal.id`.",
      requires_confirmation:
        "When true, every path from the entry to this node passes a `CONFIRM`'s `yes` edge (V009).",
      correlate:
        "Optional. A tool that declares the status updates it starts has them linked by itself after a confirmed write: the panel says \"… are linked automatically\". Set `correlate` (the panel's Advanced) only to link updates another way: `source` (an event source) and `key` (CEL, evaluated with `result`, the write's output). An explicit `correlate` replaces the declared link.",
      "correlate.source": "The event source that will call back (from the event-source catalog).",
      "correlate.key": "CEL over `result` (the write's output) giving the correlation key.",
      save_as: SAVE_AS,
    },
    edges: {
      confirmed:
        "The write succeeded (a confirmed tool outcome). Only here may the graph say it was done.",
      failed:
        "The write was refused or failed definitively, or the key was `UNKNOWN` so it was not attempted.",
      unknown:
        "The outcome stayed unknown after reconciliation. Tell the customer truthfully that it is not confirmed yet.",
    },
    example: example({
      graph: "find_account@1",
      path: ["nodes", "remember_customer"],
      yaml: `type: ACT
tool: engine.contact.link_customer
input:
  contact: conversation.contact.id
  customer_ref: "'gpuaccount:' + ctx.account.account_id"
idempotency_key: conversation.contact.id + ':' + ctx.account.account_id
save_as: ctx.link
edges:
  confirmed: found
  failed: found
  unknown: found`,
    }),
    mistakes: [
      {
        code: "V009",
        text: "No `idempotency_key`, or `requires_confirmation` is true but some path skips the `CONFIRM`'s `yes` edge.",
      },
      { code: "V008", text: "The tool is a `READ` tool (use `FETCH`)." },
      { code: "V016", text: "One of `confirmed`, `failed`, `unknown` is missing." },
    ],
  },
  AGENT: {
    purpose: [
      "A bounded, read-only investigation by the model: it calls `READ` tools in a loop (at most `max_iterations`, within `token_budget` and `timeout`) and returns a typed `output`. It never writes and never replies to the customer.",
      "It knows only its `goal` and its `input`. To make it show its evidence, give `output` a list of a local type named `EvidenceRef` with a `tool_call_id`: an id that is not one of the run's own calls is refused. A required evidence list must not be empty; set `required: false` on it to accept a finding without evidence.",
    ],
    fields: {
      goal: "The prompt (Settings → Prompts) that states what to find out.",
      input:
        "Optional: what the agent knows at the start, as name → expression (names are lowercase letters, digits and `_`). It sees nothing else of `ctx`. The values go to the model as they are, so pass only what the goal needs; an unknown value is named, not sent.",
      tools:
        "`READ` tools the agent may call; a write tool is refused (V008). An entry is a tool's name, or `{tool, bind}`: `bind` maps an argument to the expression that fixes it. The model never sees a bound argument and cannot change it. The arguments that say whose data is read (the tool's identity inputs) must be bound. List each tool once.",
      max_iterations:
        "The most model round trips. The engine has its own limit, which this can only lower.",
      token_budget:
        "The most tokens the run may use: prompt, output and thinking over all round trips.",
      timeout:
        "Optional: the most time the run may take, such as `45s`. The engine has its own limit, which this can only lower.",
      output: "The typed fields the agent returns (name → type, required).",
      save_as: SAVE_AS,
    },
    edges: {
      next: "The agent returned an output that matches `output`.",
      error:
        "The model failed, ran out of rounds, tokens or time, returned an invalid output, or cited a call it never made. Nothing is saved.",
    },
    example: example({
      graph: "diagnose_gpu_issue@1",
      path: ["nodes", "investigate"],
      yaml: `type: AGENT
timeout: 45s
goal: investigate
input:
  instance_id: ctx.target.instance_id
  complaint: ctx.complaint
tools:
  - tool: instances.get_health
    bind:
      account_id: ctx.account.account_id
      instance_id: ctx.target.instance_id
  - tool: instances.list_events
    bind:
      account_id: ctx.account.account_id
      instance_id: ctx.target.instance_id
  - knowledge.search
max_iterations: 6
token_budget: 30000
output:
  cause:
    type: string
    required: true
  evidence:
    type: list<local.EvidenceRef>
    required: true
save_as: ctx.finding
edges:
  next: tell_finding
  error: tell_engineer`,
    }),
    mistakes: [
      { code: "V008", text: "A tool that is not `READ`." },
      {
        code: "V045",
        text: "`bind` names an input the tool does not have, or gives it a wrong type.",
      },
      { code: "V044", text: "A tool's identity input is not in its `bind`." },
      { code: "V001", text: "An `input` name with capitals, spaces or dashes." },
    ],
  },
  BRANCH: {
    purpose: [
      'Routes without doing work. Two modes, chosen under "Route by" in the editor: **conditions** ("If … go to …" rows, then "Otherwise"; stored as a guarded `next` list of `{when, to}` tried in order, the last entry without `when` being the else), or **the value of a field** (`switch`): its value names the edge label to follow, with `default` for any other value. See [BRANCH routing](edges#switch).',
      "A `BRANCH` whose guard compares a counter written in the loop (`<`, `<=`, `>`, `>=`) and leaves the loop bounds that cycle for V015.",
    ],
    fields: {
      switch:
        'Empty: route by conditions (the guarded `next` list). Set ("the value of a field"; usually a field path, any CEL expression allowed): route by its value; each edge label is a value, plus `default`.',
    },
    edges: {
      next: "Guarded mode: the first branch whose `when` holds (or the else branch).",
    },
    edgesNote:
      "In switch mode the labels are the values of the expression (e.g. `SUPPORTED`) plus `default`, which is followed for any other value. See [Edges](edges#switch).",
    example: example({
      graph: "resolution_check@1",
      path: ["nodes", "any_untried"],
      yaml: `type: BRANCH
edges:
  next:
    - when: size(ctx.untried) > 0
      to: take_next
    - to: out_of_checks`,
    }),
    mistakes: [
      {
        code: "V010",
        text: "A guard can be `UNKNOWN` (it reads a freshness-limited slot or uses `first()`), and there is no `unknown` edge.",
      },
      {
        code: "V001",
        text: "A guarded list whose last entry has a `when` (the last must be the else), or an earlier entry without one.",
      },
      { code: "V016", text: "Switch mode without a `default` edge." },
    ],
  },
  CHOOSE: {
    purpose: [
      "Asks the customer to pick one option, shown as buttons. Options come either **from data** (`options`, a CEL list, with `option_id` and `option_label` per item) or from a **fixed list** (`choices` with `choice_labels`). Pick the mode with the radio buttons in the editor.",
      "The chosen value is saved to `save_as`; route on it with guards on `next`, or give extra options their own edges.",
    ],
    fields: {
      option_description:
        "Options from data only: the response for a second line under each option. Channels that draw buttons leave it out.",
      when_known:
        "Optional: what to do with a value handed over at the start. `skip` uses it without asking; `confirm` asks whether to keep it (`confirm_prompt`).",
      "when_known.mode": "`skip` or `confirm`.",
      "when_known.confirm_prompt":
        "The response that asks whether to keep the value (`confirm` only; V040).",
      "when_known.from":
        "Where the value is read: `ctx.<slot>` or `input.<name>`. Empty: the slot of `save_as`.",
      prompt: PROMPT,
      prompt_ttl: PROMPT_TTL,
      options: "Data mode: a CEL list to choose from (e.g. a list slot).",
      option_id: "Data mode: CEL over `item` giving each option's id.",
      option_label:
        "Data mode: the response rendered per item (it reads `item`) as the option's label.",
      choices: "Fixed mode: the option ids.",
      choice_labels: "Fixed mode: the response rendered per choice (it reads `item`) as its label.",
      extra_options:
        "Options outside the data, each with an id and a label response. Each adds an `option.<id>` edge.",
      "extra_options.id": "The extra option's id; its edge is `option.<id>`.",
      "extra_options.label": "The response used as the extra option's label.",
      first: "CEL: the option to put first (e.g. the last one used), or `UNKNOWN` for none.",
      save_as: SAVE_AS,
    },
    edges: {
      next: "The customer picked one of the options (the value is in `save_as`).",
      option: "`option.<id>`: the customer picked that extra option.",
    },
    example: example({
      graph: "restart_instance@1",
      path: ["nodes", "choose_next"],
      yaml: `type: CHOOSE
prompt: restart_failed
choices:
  - TRY_AGAIN
  - OPEN_TICKET
  - STOP
choice_labels: next_label
save_as: ctx.after_failure
edges:
  next:
    - when: ctx.after_failure == 'TRY_AGAIN'
      to: next_send
    - when: ctx.after_failure == 'OPEN_TICKET'
      to: file_ticket
    - to: done_not_restarted`,
    }),
    mistakes: [
      {
        code: "V016",
        text: "An extra option without its `option.<id>` edge, or an `option.<id>` edge with no such extra option.",
      },
      { code: "V011", text: "The prompt or a label names a response that does not exist." },
    ],
  },
  COLLECT: {
    purpose: [
      "Asks for one value, extracts it from the answer, validates it, and asks again (with `retry_prompts`) up to `max_attempts`. Every question counts as an attempt, also a re-entry from a later node in the same frame.",
      "`max_attempts` makes it a bounded node, so a retry loop through it passes V015.",
      '"Kind of answer" at the top of the editor fills the slot for you: **Mobile number** (10 digits, pattern only), **Email**, **Amount** (a positive decimal, optionally up to a maximum), **Date** (the AI model reads "next Monday"; saved as YYYY-MM-DD), **Yes/No**, **Free text** (optionally up to N characters), **Photo or attachment** (follows the `attachment` edge). Each sets the type, extract, pattern, check and accept; an existing node shows the kind it matches, or Custom. The slot name follows Save as until you name it.',
    ],
    fields: {
      when_known:
        "Optional: what to do with a value handed over at the start. `skip` uses it without asking; `confirm` asks whether to keep it (`confirm_prompt`).",
      "when_known.mode": "`skip` or `confirm`.",
      "when_known.confirm_prompt":
        "The response that asks whether to keep the value (`confirm` only; V040).",
      "when_known.from":
        "Where the value is read: `ctx.<slot>` or `input.<name>`. Empty: the slot of `save_as`.",
      prompt: PROMPT,
      prompt_ttl: PROMPT_TTL,
      retry_prompts: "Attempt number → the response to ask with on that attempt (e.g. 2 → a hint).",
      slot: "What to extract: a name, a type, how to extract, and an optional pattern and validator.",
      "slot.name": "The slot's name (used in traces and for the model).",
      "slot.type": "The type the answer is converted to.",
      "slot.extract":
        "`none` (whole answer): the text exactly as typed. `pattern` (pattern only): only the part that matches the pattern, no AI model. `auto` (automatic): the pattern (else the whole text) and, only if that finds nothing, the AI model. `model` (AI model first): the model proposes the value, the pattern is the fallback. The model proposes; `validate` still decides.",
      "slot.pattern":
        "A regular expression; the value is the whole match or its named group `value`.",
      "slot.validate": 'CEL over `value` (the candidate); false means "ask again".',
      accept:
        "What the answer may be: `text`, `attachment`. An attachment follows the `attachment` edge.",
      max_attempts:
        "An integer or a CEL expression (e.g. `params.max_attempts`). Past it the node follows `exhausted`.",
      save_as: SAVE_AS,
    },
    edges: {
      next: "A valid value was saved.",
      exhausted: "No valid value after `max_attempts` questions.",
      attachment: "The customer sent an attachment (when `accept` allows it).",
    },
    example: example({
      graph: "check_slowdown@1",
      path: ["nodes", "ask_job"],
      yaml: `type: COLLECT
prompt: ask_job
slot:
  name: job_text
  type: string
  extract: none
  validate: size(value) > 0
max_attempts: params.max_answer_tries
save_as: ctx.job_text
edges:
  next: read_job
  exhausted: no_job`,
    }),
    mistakes: [
      { code: "V016", text: "`next` or `exhausted` missing." },
      {
        code: "V005",
        text: "The validator does not compile, or calls a function of a connector not listed in `graph.connectors`.",
      },
      { code: "V006", text: "`save_as` names an undeclared slot." },
    ],
  },
  COMPLETE: {
    purpose: [
      "A sink: the traversal (or, in a subgraph, the frame) ends with an `outcome`. In a subgraph, the outcome selects the caller's edge and `output` is copied back to the caller.",
    ],
    fields: {
      chat_status:
        "Root graphs only (V042): a text passed on with the ending, for the system that owns the chat. The engine never reads it.",
      outcome: "The outcome code. In a subgraph it must be one of `interface.outcomes`.",
      output: "Subgraphs: interface output name → CEL expression returned to the caller.",
    },
    edges: {},
    edgesNote: "A sink has no outgoing edges.",
    example: example({
      graph: "collect_feedback@1",
      path: ["nodes", "done"],
      yaml: `type: COMPLETE
outcome: DONE`,
    }),
    mistakes: [
      { code: "V016", text: "A sink with edges." },
      { code: "V012", text: "A subgraph outcome that is not in `interface.outcomes`." },
    ],
  },
  CONFIRM: {
    purpose: [
      "A yes/no question with two buttons; a typed yes or no is understood too. Put one before every consequential `ACT` (`requires_confirmation`).",
    ],
    fields: { prompt: PROMPT, prompt_ttl: PROMPT_TTL },
    edges: {
      yes: "The customer confirmed.",
      no: "The customer declined.",
    },
    example: example({
      graph: "find_account@1",
      path: ["nodes", "confirm_account"],
      yaml: `type: CONFIRM
prompt: confirm_account
edges:
  yes: use_match
  no: ask_id`,
    }),
    mistakes: [{ code: "V016", text: "`yes` or `no` missing." }],
  },
  DECIDE: {
    purpose: [
      "Evaluates a decision table ([Policies](section-policies)): the first rule whose `when` holds sets the outputs, which are saved to `save_as`. Every decision is recorded with the rule that matched.",
    ],
    fields: {
      policy: "The policy (Settings → Policies) to evaluate.",
      save_as: SAVE_AS,
    },
    edges: {
      next: "A rule (or `on_unknown`) set the outputs. Guards on `next` usually route on them.",
      unknown: "The policy itself could not be evaluated.",
    },
    example: example({
      graph: "check_memory_errors@1",
      path: ["nodes", "judge"],
      yaml: `type: DECIDE
policy: verdict
save_as: ctx.verdict
edges:
  next: route_verdict
  unknown: unclear`,
    }),
    mistakes: [
      { code: "V010", text: "The policy has no `on_unknown`." },
      { code: "V016", text: "`next` or `unknown` missing." },
    ],
  },
  EXTRACT: {
    purpose: [
      "The model fills a typed schema (a `local.*` type) from a text value, with a confidence. (An attachment source currently follows `error`: attachment content is not stored.) Below `min_confidence` nothing is saved. The output is stored with the visit, so a resumed traversal never asks the model again.",
    ],
    fields: {
      from: "CEL: the text to read (e.g. a slot a `COLLECT` filled). An attachment (`turn.attachments[0]`) is accepted but currently follows `error`; an `UNKNOWN` source follows `unknown` if declared, else `error`.",
      prompt: "The prompt (Settings → Prompts) with the instructions.",
      schema: "The `local.*` type to fill. Its fields become the model's output schema.",
      min_confidence:
        "The output's `confidence` must be at least this (0 to 1); a missing confidence counts as below.",
      save_as: SAVE_AS,
    },
    edges: {
      next: "The model returned a value with enough confidence; it is saved with source `MODEL`.",
      low_confidence:
        "The confidence was below `min_confidence`; nothing is saved (the value is in `result` for guards).",
    },
    example: example({
      graph: "check_slowdown@1",
      path: ["nodes", "read_job"],
      yaml: `type: EXTRACT
from: ctx.job_text
prompt: read_job
schema: local.JobAnswers
min_confidence: 0.5
save_as: ctx.job
edges:
  next: find_pattern
  low_confidence: find_pattern
  error: find_pattern`,
    }),
    mistakes: [
      {
        code: "V016",
        text: "`next` or `low_confidence` missing. Add `error` too: without it a model failure fails the traversal.",
      },
      { code: "V005", text: "`schema` names a type that is not declared under Types." },
    ],
  },
  FAIL: {
    purpose: [
      "A sink for states that should not happen. The traversal ends `FAILED` with the reason.",
    ],
    fields: { reason: "A CEL string, e.g. `\"'unexpected state'\"`." },
    edges: {},
    edgesNote: "A sink has no outgoing edges.",
    example: code(`broken:
  type: FAIL
  reason: "'unexpected state'"`),
    mistakes: [{ code: "V016", text: "A sink with edges." }],
  },
  FETCH: {
    purpose: [
      "Read-only tool calls, all started at once under one deadline. Each call saves its result to a slot and cites its tool call. An optional call that fails leaves its slot `UNKNOWN`; a required one that fails follows `business_error.<reason>` if declared, else `error` (values of the calls that succeeded are still saved).",
    ],
    fields: {
      calls: "Call name → one tool call. Add a call per read.",
      "calls.tool": "A `READ` tool from a declared connector or the engine (V007, V008).",
      "calls.input":
        "Tool input name → CEL expression. An `UNKNOWN` input is left out of the request.",
      "calls.save_as": "The ctx slot this call's result is saved to.",
      "calls.optional":
        "When true, a failure of this call leaves its slot `UNKNOWN` instead of following `error`.",
      deadline:
        "One duration literal (e.g. `3s`) for all calls; reads retry transient failures within it.",
    },
    edges: {
      next: "Every required call succeeded.",
      error:
        "A required call failed (after retries) and no matching `business_error.<reason>` edge exists.",
      business_error:
        "`business_error.<CODE>`: a required call failed with that business reason (e.g. `NOT_FOUND`).",
    },
    example: example({
      graph: "restart_instance@1",
      path: ["nodes", "check_status"],
      yaml: `type: FETCH
calls:
  health:
    tool: instances.get_health
    input:
      account_id: ctx.account.account_id
      instance_id: ctx.target.instance_id
    save_as: ctx.health
edges:
  next: compare_status
  error: handoff_unavailable`,
    }),
    mistakes: [
      { code: "V008", text: "A write tool in a FETCH (use `ACT`)." },
      { code: "V007", text: "An unknown tool, or an input the tool does not take." },
      { code: "V014", text: "The tool is not `READY` in the target environment." },
    ],
  },
  HANDOFF: {
    purpose: [
      "Hands the case to a person: creates a task on a queue with the reason codes, an SLA and a summary package, sends the customer a message, and pauses until the task is released or the SLA passes. While a person owns the case, customer messages go to them.",
    ],
    fields: {
      voice_transfer_to:
        "On a phone call, the key of the destination to transfer to. Needs `customer_message`.",
      queue: "The human queue the task goes to.",
      reason_codes:
        "CEL: a non-empty list of strings, e.g. `\"['NOT_FOUND']\"` (otherwise `['UNSPECIFIED']`).",
      summary: "The response rendered for the person picking up the task.",
      customer_message: "The response sent to the customer when the handoff starts.",
      sla: "A duration or an expression (e.g. `params.handoff_sla`); default 15 minutes.",
    },
    edges: {
      release: "The person released the task; their outcome is in `result` for guards.",
      sla_breach: "The SLA passed before release; the task is cancelled.",
    },
    example: example({
      graph: "handoff@1",
      path: ["nodes", "bring_engineer"],
      yaml: `type: HANDOFF
queue: support_desk
reason_codes: "['ASKED_FOR_ENGINEER']"
summary: engineer_summary
customer_message: engineer_coming
sla: 15m
edges:
  release: done_with_engineer
  sla_breach: tell_delay`,
    }),
    mistakes: [{ code: "V016", text: "`release` or `sla_breach` missing." }],
  },
  INFORM: {
    purpose: ["Sends a message and continues without waiting."],
    fields: { message: "The response to send." },
    edges: { next: "Always, after the message is sent." },
    example: example({
      graph: "collect_feedback@1",
      path: ["nodes", "thanks"],
      yaml: `type: INFORM
message: thanks
edges:
  next: done`,
    }),
    mistakes: [{ code: "V011", text: "The message names a response that does not exist." }],
  },
  RESPOND: {
    purpose: [
      "Replies to the customer and continues. Typical use: the detour of a wait node's `turn` edge, stating the truthful status and returning to the wait.",
    ],
    fields: { message: "The response to send." },
    edges: { next: "Always, after the reply is sent." },
    example: example({
      graph: "open_ticket@1",
      path: ["nodes", "tell_reused"],
      yaml: `type: RESPOND
message: reused
edges:
  next: reused`,
    }),
    mistakes: [{ code: "V011", text: "The message names a response that does not exist." }],
  },
  SET: {
    purpose: [
      "Computes values into ctx with no tool call (source `COMPUTED`). Use it for flags, counters within a loop, copies of a fetched value you need later, or picking an item.",
    ],
    fields: {
      set: "ctx path → CEL expression. String literals need quotes (`\"'TEXT'\"`); numbers and booleans do not.",
    },
    edges: { next: "Always, after the values are set." },
    example: example({
      graph: "restart_instance@1",
      path: ["nodes", "finished_by_update"],
      yaml: `type: SET
set:
  ctx.finished_at: ctx.update.occurred_at
edges:
  next: check_result`,
    }),
    mistakes: [
      { code: "V006", text: "Setting an undeclared path." },
      {
        code: "V005",
        text: "An unquoted string literal: `TEXT` reads as a name, `'TEXT'` is the string.",
      },
    ],
  },
  SUBGRAPH: {
    purpose: [
      "Traverses another graph inside this traversal: it pushes a frame with its own ctx, passes `input`, and when the subgraph completes, its outcome selects this node's edge and its outputs are saved. The version is always pinned (`id@version`); upgrading a subgraph is an explicit edit in each caller.",
    ],
    fields: {
      graph: "The subgraph version, `id@version` (published subgraphs are listed).",
      input: "Interface input name → CEL expression.",
      save_as:
        "`ctx`: outputs go to the same-named slots this graph declares (others are dropped). `ctx.<slot>`: all outputs saved as one map.",
    },
    edges: {},
    edgesNote:
      "One edge label per outcome in the subgraph's `interface.outcomes`, and every outcome needs one (V012). The editor offers the outcomes of the pinned version.",
    example: example({
      graph: "usage_and_cost@1",
      path: ["nodes", "find_customer"],
      yaml: `type: SUBGRAPH
graph: find_account@1
input:
  purpose: "'USAGE'"
save_as: ctx
edges:
  FOUND: first_look
  NOT_FOUND: done_no_account`,
    }),
    mistakes: [
      {
        code: "V012",
        text: "No version pinned, an outcome without an edge, or a graph that ends up referencing itself.",
      },
      { code: "B003", text: "The pinned version is retired." },
    ],
  },
  WAIT_EVENT: {
    purpose: [
      "Waits until the system sends an update about the request an earlier action made (for example “technician assigned”), or until the time runs out. The builder links the wait to that action for you; an update that arrives early is kept, never lost. A loop through a wait is allowed, because each turn waits. (For developers: the correlation key comes from the action’s declared status updates or the `ACT`’s `correlate`; a wait bounds a cycle for V015; a wait no earlier action links is warned about, V032.)",
    ],
    fields: {
      source: "The authoritative event source to wait for.",
      key: "Optional and not shown: it never decided which update arrives. Older graphs may still carry one.",
      hints:
        "Non-authoritative sources that may report earlier; each adds a `hint.<source>` edge and never follows `next`.",
      save_as: "The ctx slot the event payload is saved to.",
    },
    edges: {
      next: "The authoritative event arrived.",
      timeout: "The wait's `timeout` passed first (required for this type).",
      hint: "`hint.<source>`: a hint source reported something; check the status before trusting it.",
      turn: "The customer wrote while waiting. Go to a detour (e.g. a `RESPOND` with the status) that returns to this node; the wait keeps its deadline (V018).",
    },
    example: example({
      graph: "restart_instance@1",
      path: ["nodes", "await_restart"],
      yaml: `type: WAIT_EVENT
timeout: params.callback_wait
source: instance_operation
key: ctx.operation.operation_id
hints:
  - rack_monitor
save_as: ctx.update
edges:
  next: route_update
  timeout: poll_restart
  hint.rack_monitor: check_after_hint
  turn: tell_in_progress`,
    }),
    mistakes: [
      { code: "V016", text: "No `timeout` edge, or a hint without its `hint.<source>` edge." },
      {
        code: "V018",
        text: "The `turn` detour enters another wait or never comes back to this node or a sink.",
      },
    ],
  },
  WAIT_TIMER: {
    purpose: [
      "Waits for a fixed time (for example 12 hours) and then continues, even if the server restarts meanwhile. Use it to check again later; a loop through it is allowed. (For developers: a wait bounds a cycle for V015.)",
    ],
    fields: { duration: "A duration literal or an expression (e.g. `params.poll_interval`)." },
    edges: {
      next: "The duration passed.",
      turn: "The customer wrote while waiting; the detour must come back to this node or reach a sink (V018).",
    },
    example: example({
      graph: "restart_instance@1",
      path: ["nodes", "wait_to_poll"],
      yaml: `type: WAIT_TIMER
duration: params.poll_interval
edges:
  next: poll_restart`,
    }),
    mistakes: [{ code: "V018", text: "A `turn` detour that does not return to the wait." }],
  },
}

/** Edge keys of `NodeHelp.edges` that stand for dotted labels (`option.<id>`, …). */
const PREFIX_LABELS = new Set(["option", "hint", "business_error"])

const COMMON_EDGES_NOTE =
  "Any non-sink node may also declare the common labels `error`, `timeout` and `unknown`, and `skip` when it has a guard. See [Edges](edges#common)."

function nodeTopicOf(type: NodeTypeName): HelpTopic {
  const help = NODE_HELP[type]
  const fields: HelpEntry[] = Object.entries(help.fields).map(([name, text]) =>
    field({
      anchor: name,
      title: name,
      blocks: [p(text)],
      extra: { schema: { scope: "node", type, path: name.split(".") } },
    }),
  )
  const edges: HelpEntry[] = Object.entries(help.edges).map(([label, text]) =>
    field({
      anchor: edgeAnchor(label),
      title: PREFIX_LABELS.has(label) ? `${label}.…` : label,
      blocks: [p(text)],
    }),
  )

  return {
    id: nodeTopic(type),
    group: "Cards",
    title: friendlyOf(type).title,
    summary: NODE_SUMMARIES[type],
    entries: [
      entry({
        anchor: "purpose",
        title: "What it does",
        blocks: help.purpose.map(p),
        extra: { keywords: [type] },
      }),
      entry({
        anchor: "fields",
        title: "Fields",
        blocks: [
          p(
            "Set them in the node editor (click the node on the canvas). The description, timeout and guard every node has are on [Node anatomy](nodes#common-fields).",
          ),
        ],
      }),
      ...fields,
      field({
        anchor: "unlisted",
        title: "Other fields the engine accepts",
        blocks: [{ kind: "live", source: { what: "unlistedNodeFields", type } }],
      }),
      entry({
        anchor: "edges",
        title: "Edges",
        blocks: [
          ...(help.edgesNote ? [p(help.edgesNote)] : []),
          { kind: "live", source: { what: "nodeEdges", type } },
          note(COMMON_EDGES_NOTE),
        ],
      }),
      ...edges,
      entry({ anchor: "example", title: "Example", blocks: [help.example] }),
      entry({ anchor: "mistakes", title: "Common mistakes", blocks: [mistakes(...help.mistakes)] }),
    ],
  }
}

/** The "Node anatomy" topic: what every node has, and the list of node types. */
export const NODES_TOPIC: HelpTopic = {
  id: "nodes",
  group: "For developers",
  title: "Node anatomy",
  summary:
    "What every node has (id, type, description, timeout, guard, edges) and the list of node types.",
  entries: [
    entry({
      anchor: "anatomy",
      title: "A node",
      blocks: [
        p(
          "A node has an **id** (lowercase letters, digits and `_`, unique in the graph), a **type** that decides its fields and its edge labels, the type's **config** fields, and its outgoing **edges**. Drag a type from the palette onto the canvas, then click the node to edit it.",
        ),
        code(`ask_reason:               # node id
  type: COLLECT             # node type
  description: Ask why      # shown in the builder and traces
  timeout: 5m               # optional visit deadline
  guard: "has(ctx.topic)"   # optional: when false, follow skip
  prompt: ask_reason        # config of the type
  ...
  edges:                    # label → target node
    next: read_reason
    exhausted: give_up
    skip: read_reason`),
      ],
    }),
    entry({
      anchor: "common-fields",
      title: "Fields every node has",
      blocks: [p("Shown at the top of every node editor.")],
    }),
    field({
      anchor: "title",
      title: "title",
      blocks: [p("The node's name in the builder and in traces. It changes nothing at run time.")],
    }),
    field({
      anchor: "description",
      title: "description",
      blocks: [p("Free text shown in the builder and in traces. Say why the node is there.")],
    }),
    field({
      anchor: "timeout",
      title: "timeout",
      blocks: [
        p(
          "A visit deadline (a duration such as `5m`, or an expression). When it passes, the node follows its `timeout` edge (an `AGENT` follows `error`). `WAIT_EVENT` requires it; for dialogue nodes the question's expiry is `prompt_ttl`.",
        ),
      ],
    }),
    field({
      anchor: "guard",
      title: "guard",
      blocks: [
        p(
          "A CEL condition checked before the node runs. When false the node does not run and its `skip` edge is followed. A guard needs a `skip` edge (V016). See [Guard and skip](edges#guard-skip).",
        ),
      ],
    }),
    entry({
      anchor: "types",
      title: "Node types",
      blocks: [
        p("The node types of this engine release, read from the catalog:"),
        { kind: "live", source: { what: "nodeTypes" } },
        table(
          ["Group", "Types"],
          [
            ["Dialogue", "`COLLECT`, `CONFIRM`, `CHOOSE`, `INFORM`, `RESPOND`"],
            ["Data and logic", "`FETCH`, `SET`, `DECIDE`, `BRANCH`"],
            ["AI", "`EXTRACT`, `AGENT`"],
            ["Effects", "`ACT`"],
            ["Async", "`WAIT_EVENT`, `WAIT_TIMER`, `HANDOFF`"],
            ["Hierarchy", "`SUBGRAPH`"],
            ["Sinks", "`COMPLETE`, `FAIL`"],
          ],
        ),
      ],
    }),
    entry({
      anchor: "bounded",
      title: "Bounded nodes",
      blocks: [
        list(
          "`COLLECT` with `max_attempts`.",
          "A wait: `WAIT_EVENT`, `WAIT_TIMER`, `HANDOFF`.",
          "A `BRANCH` whose guard compares a ctx value written in the cycle (`<`, `<=`, `>`, `>=`) and whose target leaves the cycle.",
        ),
        p("Every cycle in a graph must pass through one of these (V015)."),
      ],
    }),
  ],
}

/** One topic per node type, in `NODE_TYPES` order. */
export const NODE_TOPICS: readonly HelpTopic[] = NODE_TYPES.map(nodeTopicOf)
