/** The "Start here" topics: using the builder, and the concepts every other topic leans on. */
import { entry, list, note, ordered, p, table, type HelpTopic } from "../types"

/** The "Using the builder" topic: what the builder is for and the path to a live workflow. */
export const START: HelpTopic = {
  id: "start",
  group: "Start here",
  title: "Using the builder",
  summary:
    "What the builder is for, how its pages fit together, and the usual path from an idea to a live workflow.",
  entries: [
    entry({
      anchor: "what",
      title: "What you build",
      blocks: [
        p(
          "A **workflow** is what the bot does for one kind of request, drawn as cards joined by lines: ask the customer, look something up, do an action in a system, reply, finish. Customers start a workflow by saying what they want or by picking it from the main menu. A **reusable part** is a piece other workflows use, such as identifying the customer.",
        ),
        p(
          "Each workflow has your **draft** (the changes you are making), any number of saved **versions**, and at most one **live** version: the one new customers get. See [Versions](publish#lifecycle).",
        ),
      ],
    }),
    entry({
      anchor: "pages",
      title: "Pages and tabs",
      blocks: [
        table(
          ["Page", "What it does"],
          [
            [
              "Workflows",
              "Every workflow by name: who starts it, whether it is live, whether it has changes not live yet.",
            ],
            [
              "A workflow’s page",
              "Its versions (Live, Ready, Previous), what changed, where it is used, and its history.",
            ],
            [
              "Draft",
              "Four tabs: **Canvas** (the cards), **Settings** (name, how customers start it, where), **Tests**, **Go live**.",
            ],
            ["Live", "What customers can reach today, and the main menu as they see it."],
            ["Chat", "Try a workflow as a customer, in a test chat on test systems."],
            [
              "Live web chat",
              "Chat with the live workflows full screen, save the chat and share it with a view-only link.",
            ],
            [
              "Conversations",
              "Every chat with the live workflows: search, read, download or share one.",
            ],
            [
              "Connections",
              "The systems your workflows can use, and what each can look up or change.",
            ],
            ["Guide", 'This help. Every "?" in the app opens the matching entry.'],
          ],
        ),
      ],
    }),
    entry({
      anchor: "path",
      title: "From idea to a live workflow",
      blocks: [
        ordered(
          "Press **+ New workflow**, give it a name, and start blank, from a template, or as a copy of another workflow.",
          "In **Settings**, say how customers start it: what they want, what they might say, and the menu entry ([How customers start this](section-intents)).",
          "Draw the cards on the **Canvas**. Click a card to set it up in plain words ([Cards](nodes)).",
          "Press **Check for problems**. Each problem names the card and opens it ([Problems explained](validation)).",
          "Press **Chat** to try it, then **Save as test** when it went the way you wanted ([Build, try, test, go live](tasks#test)).",
          "Open **Go live**, read the checklist, write a note and confirm ([Versions](publish)).",
        ),
      ],
    }),
    entry({
      anchor: "help",
      title: "How to use this guide",
      blocks: [
        list(
          "The left column lists every topic; search looks through all of them.",
          'A "?" next to a field opens its entry in a side panel, so you never leave your work. "Open in Guide" opens the full page in a new tab.',
          "Topics under **For developers** describe the saved document and the engine underneath; you do not need them to build a workflow.",
          'Examples marked "Example from a stored graph" are taken from workflows stored here; the words in them belong to those workflows.',
        ),
      ],
    }),
  ],
}

/** The "Engine concepts" topic: the ideas every other topic leans on. */
export const CONCEPTS: HelpTopic = {
  id: "concepts",
  group: "For developers",
  title: "Engine concepts",
  summary:
    "The nouns of the engine: graphs and their versions, the orchestrator that routes a message, traversals, ctx and the facts in it.",
  entries: [
    entry({
      anchor: "graph",
      title: "Graph",
      blocks: [
        p(
          "A versioned workflow definition: **nodes** (units of work such as asking a question, reading data, deciding, writing), **edges** (labelled connections from a node to the next), and the sections nodes refer to: context slots, responses, policies, prompts, params and types.",
        ),
        p(
          "Formally it is a directed, labelled, hierarchical multigraph with bounded cycles: two nodes may be joined by several edges with different labels; retries may loop back, but every cycle passes a bounded node (V015); a `SUBGRAPH` node expands into another graph.",
        ),
      ],
    }),
    entry({
      anchor: "root-and-subgraph",
      title: "Root graph and subgraph",
      blocks: [
        table(
          ["Kind", "Started by", "Declares", "Active version"],
          [
            [
              "`ROOT`",
              "Customers, through the orchestrator (an intent or a button)",
              "`intents`, `defaults`",
              "Yes, one",
            ],
            [
              "`SUBGRAPH`",
              "Only a `SUBGRAPH` node of another graph",
              "`interface` (inputs, outputs, outcomes)",
              "No: callers pin `id@version`",
            ],
          ],
        ),
        p(
          "The kind is fixed when the graph id is first stored and cannot change (B001, `KIND_MISMATCH`). A subgraph returns through a `COMPLETE` node: its `outcome` selects the caller's edge and its `output` is copied back.",
        ),
      ],
    }),
    entry({
      anchor: "version",
      title: "Version",
      blocks: [
        p(
          "A published `id@version` is immutable. Publishing a draft assigns the next number, which is never reused, and stores the spec, the canvas layout and the scenarios with it. To change a version, start a draft from it and publish a new one.",
        ),
        p(
          "A traversal keeps the versions it started on (its root graph and every subgraph it enters), even after a newer version is activated or the old one is retired.",
        ),
      ],
    }),
    entry({
      anchor: "draft",
      title: "Draft",
      blocks: [
        p(
          "The one editable working copy of a graph id. It may be invalid while you work. Every save makes a new revision; a save carries the revision it was based on (`If-Match`), so two people never overwrite each other silently. Publishing consumes the draft.",
        ),
        note(
          "The browser keeps your unsaved edits for the open draft (all tabs share them) until you save or discard them.",
        ),
      ],
    }),
    entry({
      anchor: "active-version",
      title: "Active version",
      blocks: [
        p(
          "For a root graph, the one published version that routing offers and new traversals start on. Activating moves the pointer; **rolling back** is activating an earlier version. Subgraphs have no active version.",
        ),
        p(
          "Two active root graphs never declare the same intent: an activation that would make them clash is refused (`INTENT_CLASH`). The active version cannot be retired.",
        ),
      ],
    }),
    entry({
      anchor: "orchestrator",
      title: "The orchestrator",
      blocks: [
        p(
          "The conversation manager decides which traversal each customer message belongs to; no single graph can decide that. A message is resolved in three layers:",
        ),
        ordered(
          "Deterministic checks: the safety screen (always first), a button payload (it names its traversal and node), or an answer in the format the pending question expects (yes/no for `CONFIRM`, an option for `CHOOSE`, a matching value for `COLLECT`).",
          "The binding agent (a model) reads the message, the pending question and the open traversals, and proposes a decision: answer, new intent, resume, correction, cancel, human request, small talk or unclear. It only proposes; it never starts or replies.",
          "A deterministic dispatch policy checks that proposal and is the only part that starts, resumes or delivers to a traversal.",
        ),
        p(
          "A reply belongs to the waiting traversal by default. A new graph starts only on a confident new intent; an unclear message is clarified, never routed by guess.",
        ),
      ],
    }),
    entry({
      anchor: "intent-routing",
      title: "Intent routing",
      blocks: [
        p(
          'Each root graph lists its [intents](section-intents): an id, a description, example utterances per language and button ids. The router offers the intents of the **active versions** only. A button tap maps directly to its intent; free text goes to the binding agent, which picks among the intents or answers "none".',
        ),
        list(
          "One open traversal per root graph per case: asking for a graph that is already open resumes it instead of starting a duplicate.",
          "The intent examples are what routing learns from; write varied, realistic examples in every language the graph serves.",
        ),
      ],
    }),
    entry({
      anchor: "traversal",
      title: "Traversal",
      blocks: [
        p(
          "One run of a root graph for a case. The **walker** visits a node, records the visit, follows the edge the node chose, and continues until the traversal must pause: at a question, a wait for an event or timer, or a handoff to a person. A later message, event or timer resumes it.",
        ),
        table(
          ["Status", "Meaning"],
          [
            ["`RUNNING`", "Being walked now"],
            ["`AWAITING_INPUT`", "A dialogue node asked a question"],
            ["`WAITING_EVENT` / `WAITING_TIMER`", "Paused at `WAIT_EVENT` / `WAIT_TIMER`"],
            ["`WAITING_HUMAN`", "Handed off to a person (`HANDOFF`)"],
            ["`COMPLETED` / `FAILED` / `CANCELLED`", "Ended"],
          ],
        ),
        p(
          "A `SUBGRAPH` node pushes a **frame** (its own cursor and ctx) instead of starting another traversal; the subgraph's `COMPLETE` pops it. Every visit is checkpointed, so no completed visit runs twice.",
        ),
      ],
    }),
    entry({
      anchor: "ctx",
      title: "ctx (the traversal's context)",
      blocks: [
        p(
          "The data a traversal carries, one map per frame. Every slot is declared in the graph's [Context](section-context) section with a type and a source; reading or writing an undeclared path is a validation error (V006). Nodes write slots through `save_as` (or `SET`); expressions and templates read them as `ctx.<slot>.<field>`.",
        ),
        p(
          "A slot is written before it is read on every path (V006); validation checks this with a dataflow over the graph.",
        ),
      ],
    }),
    entry({
      anchor: "facts",
      title: "Facts and their source",
      blocks: [
        p(
          "Every ctx value is a **fact**: the value plus its provenance (where it came from, which tool call produced it, and when). The `source` of a slot says where its values come from:",
        ),
        table(
          ["Source", "Values come from"],
          [
            ["`ENTERPRISE`", "A connector tool call (an enterprise system)"],
            ["`COMPUTED`", "Deterministic code: `SET`, `DECIDE`, built-in tools"],
            ["`CUSTOMER`", "What the customer typed or chose (`COLLECT`, `CHOOSE`)"],
            ["`MODEL`", "A model (`EXTRACT`, `AGENT`)"],
          ],
        ),
        p(
          "Responses may state consequential facts (amounts, dates, ids, statuses) only from `ENTERPRISE` or `COMPUTED` values. An action is never reported as done without a confirmed tool outcome.",
        ),
      ],
      extra: { keywords: ["source", "provenance", "ENTERPRISE", "COMPUTED", "CUSTOMER", "MODEL"] },
    }),
    entry({
      anchor: "freshness",
      title: "Freshness and UNKNOWN",
      blocks: [
        p(
          "A slot may declare how long its value stays valid. Past that age the value reads as `UNKNOWN`, never as the stale value and never silently as `false`.",
        ),
        table(
          ["Freshness", "Valid for"],
          [
            [
              "`REALTIME`",
              "Only the wake that fetched it: after any question, wait or subgraph it is `UNKNOWN`",
            ],
            ["`NEAR`", "60 seconds"],
            ["`SLOW`", "1 hour"],
            ["`STATIC`", "24 hours"],
            ["a duration (`15m`, `2h`)", "That long"],
            ["none", "Never goes stale"],
          ],
        ),
        p(
          "`UNKNOWN` also comes from missing values and from functions such as `first()` of an empty list. A guard that can be `UNKNOWN` needs an `unknown` edge (V010). Test freshness with `is_fresh(ctx.x)`, not `has()`.",
        ),
      ],
      extra: { keywords: ["UNKNOWN", "stale", "REALTIME", "is_fresh"] },
    }),
    entry({
      anchor: "pii",
      title: "PII",
      blocks: [
        p(
          "Mark a context slot `pii: true` when it holds personal data (a phone number, an address, an identity document value). Flagged values are redacted in logs and exports. The flag does not change how the graph runs.",
        ),
      ],
      extra: { keywords: ["personal data", "redaction"] },
    }),
    entry({
      anchor: "assurance",
      title: "Assurance level",
      blocks: [
        p(
          "How sure the engine is that the contact is the customer: `L0` anonymous, `L1` the channel identity matches a record, `L2` verified (for example by a one-time code). A graph states the level it needs in [Requires](section-requires).",
        ),
      ],
    }),
  ],
}
