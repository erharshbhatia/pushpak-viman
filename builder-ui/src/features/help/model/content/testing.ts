/**
 * Scenarios and checks (graph-format §12, the scenario gate) and the publish lifecycle
 * (graph-format §11, HLD §9.7). Every refusal and problem code's text is the Publish tab's
 * own (`entities/release/model/refusals.ts`), not a copy, so the tab and the guide never disagree.
 */

import { EXPLANATIONS } from "@/entities/release"
import { ENTRY_KINDS, TRAVERSAL_STATUSES } from "@/entities/scenario"

import {
  code,
  entry,
  field,
  list,
  note,
  ordered,
  p,
  table,
  type HelpEntry,
  type HelpTopic,
} from "../types"

const ENTRY_HELP: Record<(typeof ENTRY_KINDS)[number], { form: string; text: string }> = {
  user: {
    form: '`user: "text"` · `user: {button: id}` · `user: {attachment: name}`',
    text: "Customer input. `{button: id}` presses the option `id` of the pending question (button ids are text).",
  },
  expect: {
    form: "`expect: {cursor, status, last_edge, says, never_says, ctx, binding, root}`",
    text: "Check the current traversal now (at least one check). The run stops at the first failed `expect`.",
  },
  advance: {
    form: "`advance: 16m` (or an integer of seconds)",
    text: "Move the test clock forward; due timers fire (question expiry, `WAIT_TIMER`, SLAs, wait timeouts).",
  },
  event: {
    form: "`event: {source, key, status, …}`",
    text: "Deliver a callback from an event source. `key` and extra values may be `$` references read from the traversal's ctx (`$order.reference_id`); keys other than `source`, `key`, `status` go into the payload.",
  },
  fault: {
    form: "`fault: {tool, kind, times: 1}`",
    text: "Inject a fault on the next calls of a tool (parsed; running it waits on harness support).",
  },
  contact: {
    form: "`contact: {channel, mobile, conversation, new: true}`",
    text: "Switch to another channel or conversation for the same customer (continuity scenarios). `new: true` opens a fresh conversation; `conversation` names one to return to later.",
  },
  crash: {
    form: "`crash: worker`",
    text: "Kill and restart the worker here (parsed; such a scenario reports `DEFERRED` until crash runs are supported).",
  },
}

/** The "Tests, field by field" topic: scenarios and checks. */
export const SCENARIOS_TOPIC: HelpTopic = {
  id: "scenarios",
  group: "Try, test and go live",
  title: "Tests, field by field",
  summary:
    "The fastest way to a test: chat in a test chat, then press [Save as test](tasks#test). What a saved test holds (the customer’s messages, system updates and time passing, and how it should end) and how the tests run; going live needs them to pass on your changes as saved.",
  entries: [
    entry({
      anchor: "suggestions",
      title: "Suggested tests",
      blocks: [
        p(
          "Generate tests for every way out of a card, or for whole routes. The loop count limits repeated visits; the maximum limits how many tests to propose. Use the model only when needed. The engine prepares test customers automatically when it can.",
        ),
        p(
          "Review the driver chips and needs-data or needs-model notes. A route that cannot be reached explains why. Accept keeps the suggested test; Edit lets you change it before keeping it; Dismiss sets it aside. Show on canvas draws the planned route, not proof that it ran.",
        ),
        note(
          "Run suggested tests explores the new suggestions. Exploration runs do not affect publishing. Only your saved tests in a gate run count towards going live. Save changes before generating, accepting or running suggestions.",
        ),
      ],
    }),
    entry({
      anchor: "coverage",
      title: "Ways covered",
      blocks: [
        p(
          "Coverage counts the ways out of cards taken in the latest finished check of these saved changes. Expand Ways not covered to open a card on the canvas. Turn on Coverage above the canvas: covered ways are solid and ways not yet covered are dashed red. Folded lines are not covered if any way they include is not covered.",
        ),
        note(
          "Coverage comes from the latest check run, whether a saved-test run or an exploration run. It is information only; it never blocks publishing.",
        ),
      ],
    }),
    entry({
      anchor: "customers",
      title: "Test customers",
      blocks: [
        p(
          "Test customers are reusable mock data for tests and test chats, never real customers. Built-in customers are read only. Create your own, or start from a customer and change its data. Accepted generated tests carry a Generated tag.",
        ),
        p(
          "Describe a test customer asks the engine model to prepare data. It needs the engine model to be configured. Review its data before relying on it. In a test, Start from this customer and change applies your changes over the chosen base.",
        ),
        note(
          "If someone else changes a customer while you edit it, saving is refused rather than overwriting their changes. Close and reopen the editor to reload it.",
        ),
      ],
    }),
    entry({
      anchor: "what",
      title: "What a scenario is",
      blocks: [
        p(
          "A scenario is a scripted conversation: customer messages, events and clock moves, with checks along the way (`expect`) and at the end (`assert`). It runs against the mock enterprise world with the real model tiers, so checks look at outcomes (cursor, edges, tool calls, what was said), never at exact wording.",
        ),
        table(
          ["Field", "Meaning"],
          [
            ["`id`", "Unique id (`S1`, `S2`, …)"],
            ["`title`", "What the scenario shows"],
            ["`fixture`", "Optional: the mock data set loaded before the run"],
            ["`contact`", "The starting channel identity (default `{channel: CLI}`)"],
            ["`script`", "The entries, in order (non-empty)"],
            ["`assert`", "Optional whole-scenario checks after the last entry"],
            ["`repeat`", "How many consecutive passing runs it needs (default 1)"],
          ],
        ),
      ],
    }),
    entry({
      anchor: "editor",
      title: "Writing scenarios in the builder",
      blocks: [
        ordered(
          'Scenarios tab → "Add scenario". Fill id and title; pick the fixture, and the mobile follows it (the lists need preview worlds on engine-api; without them, type the names).',
          'Add script entries with the entry kind picker and "Add entry"; reorder with the arrows. A customer entry either says text or taps a button: "taps" lists the buttons of the node the last `expect` cursor names (yes/no, the fixed choices and extra options; after the customer says "menu", the topics of this graph).',
          'In an `expect`, pick the cursor from the node list (nodes inside a subgraph are `subgraph/node`), write "Says" and "Never says" one phrase per line, and add saved values (a context path and the value it must hold).',
          'Add assert checks at the end: outcome, visited nodes, visit counts, tool calls, decisions, records created. "Advanced: JSON" is there for anything else.',
          '"Validate" checks the syntax; "Save scenarios" stores them with the draft (a new revision).',
          '"Run check" runs every scenario on the draft as saved (save first).',
        ),
      ],
    }),
    entry({
      anchor: "script",
      title: "Script entries",
      blocks: [p("Each script entry is a mapping with exactly one key:")],
    }),
    ...ENTRY_KINDS.map((kind): HelpEntry =>
      field({
        anchor: `entry.${kind}`,
        title: kind,
        blocks: [p(ENTRY_HELP[kind].form), p(ENTRY_HELP[kind].text)],
      }),
    ),
    entry({
      anchor: "expect",
      title: "expect checks",
      blocks: [
        table(
          ["Check", "Passes when"],
          [
            [
              "`cursor: sub/node`",
              "The cursor is at this frame path: graph ids of the frames below the root, then the node id",
            ],
            [
              "`status: AWAITING_INPUT`",
              `The traversal has this status (${TRAVERSAL_STATUSES.map((s) => `\`${s}\``).join(", ")})`,
            ],
            [
              "`last_edge: turn`",
              "The last edge by which the traversal left a pause has this label",
            ],
            [
              "`says: [text]`",
              "Each text appears in a reply sent since the last input entry (case- and space-insensitive)",
            ],
            ["`never_says: [text]`", "No reply since the last input entry contains any of these"],
            ["`ctx: {path: value}`", "Each ctx path holds the value; numbers compare by value"],
            [
              "`binding: {act, target}`",
              "The last customer turn was dispatched with this dialogue act, to a traversal of this root graph",
            ],
            [
              "`root: graph_id`",
              "Not a check: the other checks read the latest traversal of that root graph",
            ],
          ],
        ),
      ],
    }),
    entry({
      anchor: "assert",
      title: "assert checks",
      blocks: [
        table(
          ["Check", "Passes when"],
          [
            ["`outcome: X`", "The latest traversal of the graph under test ended with outcome `X`"],
            [
              "`outcomes: {graph: X}`",
              "The latest traversal of each named root graph ended with that outcome",
            ],
            ["`visited: [a, b]`", "Each node was visited, in this relative order"],
            [
              "`visit_count: {node: n}`",
              "Exact number of visits (a question asked and answered is 2 visits; a `SUBGRAPH` node 2)",
            ],
            ["`tool_calls: {tool: n}`", "Exact number of logical calls of the tool"],
            ["`decisions: {policy: rule}`", "The latest decision of the policy matched this rule"],
            ["`created: {kind: n}`", "Exact number of records of that kind the mock world created"],
          ],
        ),
      ],
    }),
    entry({
      anchor: "check",
      title: "What a check verifies",
      blocks: [
        p(
          "A check runs every scenario of the draft on a throwaway copy of the engine, with the draft installed as the version it would become and the published versions it calls. It passes when every scenario passes all its runs (`repeat`).",
        ),
        list(
          "A check belongs to one revision and content of the draft: saving again makes it stale, and publishing needs a passed check of exactly what is saved.",
          "Status: `PENDING`, `RUNNING`, then `PASSED`, `FAILED` (a scenario failed: the report names the check and its line) or `ERROR` (it could not run, e.g. a model was unavailable).",
          "Scenarios that need a model use the real model tiers; without model access they end `ERROR`.",
        ),
        note("The check report lists each failed scenario with the failing check."),
        p(
          'A check is run by the check worker. If it stays `PENDING` for 20 s, the tab says no checker is picking it up: start the worker (see the builder UI README). "Cancel" stops following it; the check stays queued and runs once a worker starts.',
        ),
        p(
          "A subgraph has no traversal of its own: its scenarios run through a root graph that pins it, and name its nodes by frame path (`collect_feedback/ask_rating`).",
        ),
      ],
    }),
    entry({
      anchor: "example",
      title: "Example",
      blocks: [
        code(`- id: S1
  title: Asks once, the customer answers, it completes
  script:
    - user: "hello"
    - expect: {status: AWAITING_INPUT, cursor: ask_reason}
    - user: "it stopped working"
    - expect: {says: ["Thanks"]}
  assert:
    outcome: DONE
    visited: [ask_reason, read_reason]`),
      ],
    }),
  ],
}

/** The refusal and problem codes the Publish tab explains, as guide entries. */
function refusalEntries(): HelpEntry[] {
  return Object.entries(EXPLANATIONS).map(([refusalCode, explanation]) =>
    field({
      anchor: `refusal.${refusalCode}`,
      title: `${refusalCode}: ${explanation.title}`,
      blocks: [p(explanation.meaning), p(`What to do: ${explanation.action}`)],
      extra: {
        keywords: [refusalCode],
      },
    }),
  )
}

/** The "Versions: live, ready, previous, offline" topic: the publish lifecycle. */
export const PUBLISH_TOPIC: HelpTopic = {
  id: "publish",
  group: "Try, test and go live",
  title: "Versions: live, ready, previous, offline",
  summary:
    "What happens when a workflow goes live, how its versions are listed, how to undo a release or take a workflow offline, and what each refusal means.",
  entries: [
    entry({
      anchor: "lifecycle",
      title: "How a workflow’s versions are listed",
      blocks: [
        table(
          ["Shown as", "What it means"],
          [
            [
              "Draft",
              "Your changes, not live yet. Only one per workflow; it may still have problems.",
            ],
            [
              "Live",
              "The version new customers get. At most one per workflow, and none when it is offline.",
            ],
            [
              "Ready, not live",
              "A saved version you can make live later; customers do not get it.",
            ],
            ["Previous", "A version that was live before. **Make live…** brings it back."],
            [
              "Retired",
              "Never used again. Customers already in a conversation on it still finish on it.",
            ],
          ],
        ),
        note("A saved version never changes. Its number is never used again."),
      ],
      extra: { keywords: ["draft", "published", "active", "retired", "version", "lifecycle"] },
    }),
    entry({
      anchor: "gate",
      title: "The Go live checklist",
      blocks: [
        p("The **Go live** tab checks your saved changes before anything goes live:"),
        list(
          "**Works in tests**: there is at least one test and every test passed on these exact changes. **Run the tests now** runs them.",
          "**No problems found**: nothing would stop the workflow from running (notes that are only advice do not block).",
          "**What changes**: the cards and messages that differ from the live version.",
        ),
        note("Unsaved changes are not part of it: save first."),
      ],
      extra: { keywords: ["gate", "checklist", "publish", "ready"] },
    }),
    entry({
      anchor: "publish-action",
      title: "Go live",
      blocks: [
        p(
          "Write a short note saying what changed, press **Go live…**, read who gets the new version, and confirm. New conversations start on it; customers already in a conversation finish on the version they started. Your draft becomes the new version.",
        ),
        p(
          "**Save as a ready version (not live)** keeps the version without changing what customers get. A reusable part is never live by itself: **Make available to other workflows** saves a version they can use.",
        ),
      ],
      extra: { keywords: ["publish", "go live", "release", "note"] },
    }),
    entry({
      anchor: "activate",
      title: "Make an earlier or ready version live",
      blocks: [
        p(
          "**Make live…** on a version (on the workflow’s page) makes it the one new customers get, after you confirm. Running conversations keep theirs. It is refused when another live workflow already answers one of the same requests.",
        ),
      ],
      extra: { keywords: ["activate", "make live", "INTENT_CLASH"] },
    }),
    entry({
      anchor: "rollback",
      title: "Undo go-live",
      blocks: [
        p(
          "**Undo go-live** makes the version that was live before live again. Nothing is deleted: the newer version stays as **Ready, not live** and can be made live again.",
        ),
        p(
          "**Take offline…** stops offering the workflow to new customers without replacing it. Running conversations finish on their version; **Make live…** brings it back.",
        ),
      ],
      extra: { keywords: ["roll back", "rollback", "undo", "offline", "deactivate"] },
    }),
    entry({
      anchor: "retire",
      title: "Retire a version",
      blocks: [
        p(
          "**Retire…** first shows whether customers are still in a conversation on the version, then asks you to confirm. A retired version can never be live again; those conversations finish on it. The live version cannot be retired (make another live, or take the workflow offline, first). A reusable part’s version that live workflows use shows a warning first.",
        ),
      ],
      extra: { keywords: ["retire"] },
    }),
    entry({
      anchor: "audit",
      title: "History",
      blocks: [
        p(
          "Every change is listed with who made it and when: changes saved (grouped), tests run, versions saved, made live, taken offline and retired.",
        ),
      ],
      extra: { keywords: ["audit", "history", "events"] },
    }),
    entry({
      anchor: "refusals",
      title: "When something is refused",
      blocks: [
        p(
          "What each refusal means, and what to do. The screen shows the plain sentence; the code is for developers.",
        ),
      ],
    }),
    ...refusalEntries(),
  ],
}
