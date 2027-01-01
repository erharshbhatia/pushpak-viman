/**
 * Every diagnostic code validation can report (graph-format §10, the builder's B-codes, the
 * scenario checker's `SCENARIO`) with its meaning and fix, and the glossary. A unit test reads
 * the codes from the engine and simulator source and fails when one has no entry here.
 */
import { entry, field, p, type HelpEntry, type HelpTopic } from "../types"

interface CodeHelp {
  rule: string
  meaning: string
  fix: string
  severity?: "warning"
}

/** Each validation code: the rule it checks, what a finding means and how to fix it. */
export const VALIDATION_CODES = {
  V001: {
    rule: "Structure matches the schema",
    meaning:
      "The document does not have the shape the engine expects: an unknown key (often a typo such as `promt`), a wrong value type, an unknown node type, a key defined twice, or a guarded edge list whose else is not last.",
    fix: 'Fix the key or value at the path shown. In the builder, unknown keys of a node are listed under "Other fields (kept as they are)".',
  },
  V002: {
    rule: "Every edge target is a node",
    meaning:
      "An edge (or the entry, or `on_prompt_expired`) points at a node id that does not exist.",
    fix: "Pick an existing target in the Edges section, or restore the renamed node.",
  },
  V003: {
    rule: "Every node is reachable",
    meaning: "A node cannot be reached from the entry node or from `defaults.on_prompt_expired`.",
    fix: "Connect an edge to it, or delete it.",
  },
  V004: {
    rule: "Every node reaches a sink",
    meaning:
      "From some node no path leads to a `COMPLETE` or `FAIL` (a dead end or a closed loop).",
    fix: "Add the missing edge toward a sink, or end that path with a `COMPLETE`.",
  },
  V005: {
    rule: "Every expression compiles and its types resolve",
    meaning:
      "A CEL expression does not parse, uses an unknown name or function, has the wrong number of arguments, is nested too deep, or reads a path its declared type does not have. Also: a type does not resolve, or a connector type, tool or function is used without its connector in `graph.connectors`.",
    fix: "Read the message at the field (the CEL inputs check as you type). Quote string literals (`'TEXT'`); declare the slot, param or type; list the connector.",
  },
  V006: {
    rule: "ctx paths are declared and written before read",
    meaning:
      "A node reads or writes a ctx path that is not declared under Context, or reads it on a path where nothing has written it yet.",
    fix: "Declare the slot (Settings → Context), or make sure every path writes it first (or guard the read with `has()`).",
  },
  V007: {
    rule: "Tools exist and inputs match",
    meaning:
      "A tool is unknown, belongs to a connector the graph does not list, or is given an input it does not take or lacks a required one.",
    fix: "Pick the tool from the picker (it lists the catalog) and fill its inputs from the suggested keys.",
  },
  V008: {
    rule: "Read nodes read, write nodes write",
    meaning: "`FETCH` or `AGENT` uses a write tool, or `ACT` uses a read tool.",
    fix: "Use `FETCH` for reads and `ACT` for writes.",
  },
  V009: {
    rule: "An action is sent once, and confirmed when it must be",
    meaning:
      "An action that changes something in a system must never be sent twice by mistake, and some must be confirmed by the customer first. This card does not say how to tell one request from another (its duplicate prevention), or a path reaches it without the customer saying yes. (For developers: an `ACT` without `idempotency_key`, or with `requires_confirmation` reachable without a `CONFIRM`’s `yes` edge.)",
    fix: "Open the card and choose what makes a request the same one (the automatic choice is usually right); put a yes/no question before it on every path and connect its “yes” toward it.",
  },
  V010: {
    rule: "UNKNOWN is handled",
    meaning:
      "A condition (edge guard, `switch`, node guard) can be `UNKNOWN` and the node has no `unknown` edge, or a policy has no `on_unknown`. A condition can be `UNKNOWN` when it uses `UNKNOWN` or a function that returns it (`first`, `last`, `sort_by`, `pct_change`), or reads a freshness-limited slot after a question, wait or subgraph.",
    fix: "Add an `unknown` edge, protect the read with `is_fresh()`, re-fetch the value in this wake, or add `on_unknown` to the policy.",
  },
  V011: {
    rule: "Responses exist and templates are valid",
    meaning:
      "A node names a response that does not exist; a template does not parse, uses an unknown filter or reads an undeclared variable; or an `LLM_PHRASED` response lacks `evidence` or `fallback`.",
    fix: "Pick the response from the picker; fix the template (the editor checks it live); add evidence and a fallback.",
  },
  V012: {
    rule: "Subgraph references are sound",
    meaning:
      "A `SUBGRAPH` node does not pin a version, lacks an edge for one of the subgraph's outcomes, or graphs reference each other in a cycle.",
    fix: "Pin `id@version`; add an edge per outcome; break the cycle.",
  },
  V013: {
    rule: "Root graphs have intents; subgraphs have an interface",
    meaning:
      "A workflow customers start has no way to start, or a way to start has nothing customers might say; or a reusable part does not say what it gives back.",
    fix: "Settings → How customers start this: add the phrases customers use. For a reusable part, add a Finish card (its outcome is what callers see).",
  },
  V014: {
    rule: "Tools are ready in the target environment",
    meaning:
      "A tool the graph uses is not `READY` in the environment validation targets (Publish tab, Target).",
    fix: "Pick another target, or wait until the connector operation is ready there.",
  },
  V015: {
    rule: "Every cycle is bounded",
    meaning: "A loop does not pass a bounded node, so it could run forever.",
    fix: "Pass the loop through a `COLLECT` with `max_attempts`, a wait node, or a `BRANCH` that compares a counter the loop updates and leaves the loop.",
  },
  V016: {
    rule: "Edge labels match the node type",
    meaning:
      "A node lacks a required label, has a label its type does not allow, has a guard without `skip` (or `skip` without a guard), or is a sink with edges. On a CHOOSE with fixed answers, `next` is required unless every answer has its own `choice.<answer>` exit, and a `choice.<answer>` exit must name a listed answer.",
    fix: "Open the node: the Edges section marks required labels and offers the allowed ones.",
  },
  V017: {
    rule: "Question expiry is defined",
    meaning:
      "A root graph lacks `defaults.prompt_ttl` or `defaults.on_prompt_expired`, or that node does not exist or cannot reach a sink.",
    fix: "Settings → Defaults.",
  },
  V018: {
    rule: "Turn detours come back",
    meaning:
      "A wait node's `turn` edge leads somewhere that never returns to the same wait node or to a sink, or enters another wait or loops.",
    fix: "End the detour with an edge back to the wait node (typically `RESPOND` → wait).",
  },
  V019: {
    rule: "Switch cases can match",
    severity: "warning",
    meaning:
      "A `BRANCH` switches on a field with a fixed set of values (a list of choices, yes/no, or a whole number), and one of its cases is not one of them, often a typo such as `PAYED` for `PAID`. That case never runs; those values go to `default`.",
    fix: "Rename the case to one of the values shown in the message, or remove it.",
  },
  V020: {
    rule: "Policy rules set their outputs",
    severity: "warning",
    meaning:
      'A decision-table rule (or the "if data is missing" row) sets a column that is not one of the policy\'s outputs, usually left behind after an output was renamed or removed; or it sets a value the output cannot hold, such as a misspelt choice or text where yes/no is expected.',
    fix: "Remove the stray column, or declare it as an output; pick one of the listed values (in quotes for text).",
  },
  V021: {
    rule: "Subgraph inputs and outputs fit",
    severity: "warning",
    meaning:
      "A `SUBGRAPH` node passes a value of another type than the subgraph's input expects (for example text where an account is expected), or saves the results into a field that cannot hold them.",
    fix: "Pick a field of the input's type (the subgraph's inputs and outputs list their types), or save the results to a field of a matching type.",
  },
  V022: {
    rule: "A timeout this node uses",
    severity: "warning",
    meaning:
      "A node sets a timeout, but its type ignores it, so nothing happens when the time runs out. Only `FETCH` and `ACT` (a limit on the call to the system), `AGENT` (a limit on the whole run) and `WAIT_EVENT` (how long to wait) use it.",
    fix: "Remove it. To end a question after a while, set its expiry (`prompt_ttl`) and add a `timeout` edge.",
  },
  V023: {
    rule: "Values are used as their type allows",
    severity: "warning",
    meaning:
      "A condition or value is written correctly but compares or counts the wrong kind of value, so it is never true or fails when it runs: counting one record instead of a list, comparing a list or a number with text, or comparing a choice field with a value it never has.",
    fix: "Compare with a value of the field's type (the message says what the field holds), or count a list field.",
  },
  V024: {
    rule: "Business error edges the tools return",
    severity: "warning",
    meaning:
      "A `FETCH` routes on `business_error.<CODE>`, but none of the node's tools lists that code among the business errors it can return (the tool catalog shows each tool's codes). The edge is never taken: usually a typo such as `NOT_FUOND`, so the case falls to `error` instead.",
    fix: "Rename the edge to one of the codes the message lists, or remove it. Tools that list no codes are not checked.",
  },
  V025: {
    rule: "Node titles are unique",
    severity: "warning",
    meaning:
      "Two nodes of this graph have the same title (compared ignoring case and surrounding spaces). A title is only the name shown for a node, so nothing breaks, but traces, pickers and the canvas show two nodes with one name.",
    fix: "Give each node its own title.",
  },
  V026: {
    rule: "Messages read fields that exist",
    severity: "warning",
    meaning:
      "A message (or question) reads a detail of a saved value that the value does not have, for example the ticket number under a misspelt name. When the message is sent it cannot be written, so the conversation stops there.",
    fix: "Pick the detail again from the list of what the saved value holds, or correct the name.",
  },
  V027: {
    rule: "Channels the engine knows",
    severity: "warning",
    meaning:
      "A channel is named that the engine does not have (for example “Chatbot”), so the workflow is never offered there; or a message has wording for a channel name that is never used (channel names in messages are lower case, such as `whatsapp`).",
    fix: "Choose the channels from the list (Website chat, WhatsApp, …), and use the lower-case channel name, or `default`, for message wording.",
  },
  V028: {
    rule: "Intents say what the customer wants",
    severity: "warning",
    meaning:
      "A way customers start this workflow has no description, or no example phrases. The assistant matches what a customer writes against these, so customers are unlikely to reach this workflow.",
    fix: "Describe in a sentence what the customer wants, and add a few phrases customers would write.",
  },
  V029: {
    rule: "Messages are not empty",
    severity: "warning",
    meaning:
      "A message has no text, an AI-worded message has neither instructions nor text, or its fallback wording (sent when the AI cannot answer) is empty, so the customer would get an empty message.",
    fix: "Write what the customer should read, or remove the message.",
  },
  V030: {
    rule: "Ids have no spaces",
    severity: "warning",
    meaning:
      "A name that is used as an id (an intent, a menu button, a saved value, a setting, a message) contains spaces, so it cannot be used in a condition and is easy to mistype elsewhere.",
    fix: "Use underscores instead of spaces (the message suggests one).",
  },
  V031: {
    rule: "Everything declared is used",
    severity: "warning",
    meaning:
      "A saved value, setting, type, decision table, message or question is declared but nothing in the workflow uses it, usually something added while building and never connected, or left behind after its last use was deleted.",
    fix: "Remove it, or use it where it was meant to be.",
  },
  V037: {
    rule: "A wait for updates says which request it waits for",
    meaning:
      "A wait for updates (WAIT_EVENT) after an action that starts them does not name the reference it waits for. A retry loop makes several requests, so an update about an earlier one could end the wait.",
    fix: "Pick the request the wait follows (the builder suggests the reference the action returned), or use the one-click fix.",
  },
  V032: {
    rule: "A wait for updates follows the action that starts them",
    severity: "warning",
    meaning:
      "A wait for updates (WAIT_EVENT) listens to a system whose updates no action before it starts, so no update can reach it (unless another workflow, such as the one that uses this one, started them).",
    fix: "Put the action that starts these updates (for example, opening the ticket) before the wait, or pick what the wait waits for again.",
  },
  V038: {
    rule: "A request for a person reaches one",
    meaning:
      "`defaults.on_human_request` is on a reusable part, names a node that does not exist, or leads to one that never ends. A warning when no person can be reached from it.",
    fix: "Point it at a `HANDOFF` (or a part that hands over) that ends the workflow, or remove it.",
  },
  V039: {
    rule: "Values shared between workflows match the vocabulary",
    meaning:
      "`accepts` or `offers` names a value the vocabulary does not have, or a slot that is missing, of another type, or already used. They belong on root graphs only.",
    fix: "Use a name from the vocabulary and a declared slot of exactly its type.",
  },
  V040: {
    rule: "A question that may skip knows how",
    meaning:
      "`when_known` is incomplete: `confirm` needs a `confirm_prompt`, `skip` takes none, and `from` must be a declared slot or input of the type the question saves.",
    fix: "Add the keep-or-change question, or fix where the value is read from.",
  },
  V041: {
    rule: "A carried value is seen before it is used",
    severity: "warning",
    meaning:
      "A question that skips on a known value feeds an action that needs confirmation, so the customer would not see that value before confirming.",
    fix: "Use `confirm` instead of `skip`, or show the value in the confirmation question.",
  },
  V042: {
    rule: "Only a workflow sets the chat status",
    meaning:
      "A reusable part’s `COMPLETE` sets `chat_status`, but a part returns to its caller and does not end the chat.",
    fix: "Remove it there and set it on the calling workflow’s ending.",
  },
  V043: {
    rule: "The name of a request is fit for customers",
    meaning:
      "An intent’s `about` is blank, longer than one line or 60 characters, or contains braces or an id.",
    fix: "Write it as a short phrase in the customer’s words, such as “restarting your instance”.",
  },
  V044: {
    rule: "The AI cannot choose whose data it reads",
    meaning:
      "An `AGENT` may use a tool whose identity input (such as the account) is not fixed by the workflow, so the model could read another customer's data.",
    fix: "In the node's tools, fix that input under “Fixed for …”: pick the saved value it must always use.",
  },
  V045: {
    rule: "A value fixed for an AI tool fits the tool",
    meaning:
      "An `AGENT` tool's `bind` names an input the tool does not have, or gives it a value of the wrong type. Every call of the tool would fail, and only the model would see it.",
    fix: "Under “Fixed for …” in the node's tools, remove the unknown input or pick a value of its type.",
  },
  V046: {
    rule: "The customer does not decide whose data the AI reads",
    severity: "warning",
    meaning:
      "The value fixed for an `AGENT` tool's identity input (such as the account) is something the customer said or a model wrote, not something a look-up returned. A customer could name another customer's account.",
    fix: "Look the value up from the customer's verified contact earlier in the workflow, and pick what that look-up returned.",
  },
  V047: {
    rule: "The AI is given no personal data",
    meaning:
      "An `AGENT` node's `input` passes a personal detail to the model: a value marked `pii`, the customer's contact address, or a field the connector marks as personal, also inside a whole record.",
    fix: "Leave it out, or pass only the fields the AI needs.",
  },
  V034: {
    rule: "No placeholders left in",
    severity: "warning",
    meaning:
      "Something the builder added as a placeholder was left as it is: a way to start that was never named, a shared setting with no value, an entry still called “param”, “response” or “prompt”, or phrases or wording under a language name that is not a language code (“Hindi”, “en_2”), which is never used for any customer.",
    fix: "Name it, give it a value, or pick the language from the list.",
  },
  V035: {
    rule: "Menu labels fit WhatsApp’s menu buttons",
    severity: "warning",
    meaning:
      "A “Show on the main menu as” label is longer than the 20 characters WhatsApp shows on a menu button, so customers there see it cut short with “…” (a menu of more than three entries is a list, which shows 24), or a label is empty, so the menu shows the workflow’s name instead.",
    fix: "Shorten the label to 20 characters or fewer, or remove the empty one.",
  },
  B001: {
    rule: "Identity matches the draft",
    meaning:
      "The document's `graph.id` or `graph.kind` differs from the draft, or the graph id is stored with another kind.",
    fix: "Keep the id and kind of the draft (the General panel shows them).",
  },
  B002: {
    rule: "Intent served elsewhere",
    severity: "warning",
    meaning:
      "A root intent is already served by another graph id's active version. Publishing is allowed; activating is refused.",
    fix: "Rename or remove the intent, or retire the other graph's active version first.",
  },
  B003: {
    rule: "No retired subgraph version",
    meaning:
      "A `SUBGRAPH` node pins a retired version (retired versions only finish traversals already on them).",
    fix: "Pin a published version of the subgraph.",
  },
  SCENARIO: {
    rule: "Scenario syntax",
    meaning:
      "A scenario does not have the shape the checker expects: a missing id or script, an entry with more than one key, an unknown check or key.",
    fix: 'Fix the scenario at the path shown (Scenarios tab; "Validate" lists them).',
  },
} satisfies Record<string, CodeHelp>

function codeEntries(): HelpEntry[] {
  return Object.entries<CodeHelp>(VALIDATION_CODES).map(([code, help]) =>
    field({
      anchor: code,
      title: `${help.rule}${help.severity ? " (advice)" : ""} · ${code}`,
      blocks: [p(help.meaning), p(`Fix: ${help.fix}`)],
      extra: {
        keywords: [code],
      },
    }),
  )
}

/** The "Problems explained" topic: every validation code. */
export const VALIDATION_TOPIC: HelpTopic = {
  id: "validation",
  group: "Reference",
  title: "Problems explained",
  summary:
    "Every problem validation can report, what it means and how to fix it: things to fix, suggestions, and problems with tests.",
  entries: [
    entry({
      anchor: "about",
      title: "How validation works",
      blocks: [
        p(
          '"Run validation" judges the draft as the version it would become (`id@next`), for a target environment. Errors block publishing; warnings do not. Each finding names a code, a message and the YAML path; the canvas marks the node and the editor shows the finding at its field. CEL and template fields are also checked as you type.',
        ),
      ],
    }),
    entry({
      anchor: "codes",
      title: "Codes",
      blocks: [p("Codes in the order the validator checks them.")],
    }),
    ...codeEntries(),
  ],
}

const GLOSSARY = {
  "Active version":
    "The published version of a root graph that routing offers and new traversals start on. [More](concepts#active-version)",
  "Binding agent":
    "The model layer of the orchestrator that proposes which traversal a message belongs to; it never acts. [More](concepts#orchestrator)",
  Case: "One business issue; it may span conversations and channels. A traversal belongs to one case.",
  Check:
    "A run of every scenario of a draft as saved; publishing needs a passed one. [More](scenarios#check)",
  Connector:
    "A package that provides the types, tools and CEL functions of one enterprise system, under its namespace.",
  Conversation: "One dialogue thread on one channel. It serves a focus stack of traversals.",
  ctx: "The data a traversal carries, per frame; every slot declared in Context. [More](concepts#ctx)",
  Cursor: "The node a traversal (frame) is at.",
  Draft: "The one editable working copy of a graph id. [More](concepts#draft)",
  Edge: "A labelled connection from a node to the next. [More](edges#labels)",
  "Edge label": "The outcome that selects an edge: `next`, `yes`, `confirmed`, an outcome code…",
  "Entry node": "The node every traversal of a graph starts at.",
  Fact: "A ctx value with its provenance: source, tool call and time. [More](concepts#facts)",
  "Focus stack": "The traversals a conversation is serving; the top one receives the next message.",
  Frame: "One level of a traversal's subgraph stack: graph version, cursor and ctx.",
  Freshness:
    "How long a ctx value stays valid before it reads as `UNKNOWN`. [More](concepts#freshness)",
  Graph:
    "A versioned workflow definition: nodes, edges and the sections they use. [More](concepts#graph)",
  "Graph registry":
    "The compiled graphs a process holds, by `id@version`, loaded from the database.",
  "Graph runtime": "The durable service that starts, resumes and signals traversals.",
  Guard:
    "A CEL condition on an edge (first true one wins) or on a node (false: skip). [More](edges#guarded)",
  Intent: "What a customer wants, declared by a root graph with examples. [More](section-intents)",
  Node: "One unit of work in a graph. [More](nodes)",
  "Node executor": "The engine code that performs one node type's work.",
  "Node type": "The kind of a node; decides its fields and its edge labels.",
  Outcome:
    "How a traversal or subgraph ended (`COMPLETE`'s outcome); a subgraph's outcome selects the caller's edge.",
  Param: "A named constant of a graph, read as `params.<name>`.",
  Policy: "A decision table evaluated by a `DECIDE` node. [More](section-policies)",
  Response:
    "A customer-visible message, by id: a template or a phrased message. [More](section-responses)",
  "Root graph": "A graph customers start; it declares intents. [More](concepts#root-and-subgraph)",
  Scenario: "A scripted conversation that tests a graph. [More](scenarios)",
  Sink: "A node with no outgoing edges: `COMPLETE` or `FAIL`.",
  Subgraph:
    "A graph entered only through a `SUBGRAPH` node; it declares an interface. [More](concepts#root-and-subgraph)",
  Traversal: "One run of a root graph for a case. [More](concepts#traversal)",
  UNKNOWN:
    "The value of a missing or stale fact; conditions that can be `UNKNOWN` need an `unknown` edge.",
  Visit: "One run of one node by a traversal, recorded in the visit log.",
  Walker: "The engine part that visits nodes and follows edges until a traversal must pause.",
} satisfies Record<string, string>

export const GLOSSARY_TOPIC: HelpTopic = {
  id: "glossary",
  group: "Reference",
  title: "Glossary",
  summary: "The words the builder and the engine use, in one line each.",
  entries: Object.entries(GLOSSARY)
    .toSorted(([a], [b]) => a.localeCompare(b))
    .map(([term, text]) =>
      entry({
        anchor: term.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
        title: term,
        blocks: [p(text)],
      }),
    ),
}
