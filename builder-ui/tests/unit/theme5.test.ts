/**
 * The pure helpers behind the pages and leftovers — the stored menu
 * label, the live menu entries, the plain diff, the one-line test summary, the derived part
 * interface and the business refusal in the test chat.
 */
import { describe, expect, it } from "vitest"

import { diffDocuments } from "@/entities/flow/model/diff"
import {
  menuButtonOf,
  menuLabelOf,
  menuLabelsOf,
  withMenuButton,
  withMenuLabel,
  withMenuLabelIn,
} from "@/entities/flow/model/intents"
import { scenarioSummary } from "@/features/test-reading"
import { exitWords, reasonLabel, refusalOf } from "@/pages/chat/model/business-refusal"
import {
  cardsWithChangedMessages,
  plainChanges,
  sideLabel,
  wordingOf,
} from "@/pages/diff/model/plainDiff"
import {
  derivedInterface,
  inputsRead,
  withDerivedInterface,
} from "@/pages/draft/model/graph/part-interface"
import { entryUsing, liveMenuEntries } from "@/pages/draft/model/settings/live-menu"
import { migrateMenuLabels } from "@/pages/draft/model/settings/menu-labels"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { traversalReport, visit } from "./support/dto-factories"
import { objectAt } from "./support/json"

const BUTTON = "menu.report_slow_job_memory_issue"
const LABEL = "Report Slow Job/Memory Issue"

describe("menu labels in the spec", () => {
  const intent: JsonObject = { id: "SLOW_JOB", buttons: [BUTTON] }

  it("stores the label as typed in menu_label.en, not rebuilt from the button id", () => {
    const labelled = withMenuLabel(intent, LABEL)

    expect(labelled).toEqual({ id: "SLOW_JOB", buttons: [BUTTON], menu_label: { en: LABEL } })
    expect(menuLabelOf(labelled)).toBe(LABEL)
    expect(menuLabelOf(intent)).toBe("Report slow job memory issue")
    expect(menuLabelOf({ id: "X", menu_label: { en: LABEL } })).toBe("")
  })

  it("keeps other languages, and taking it off the menu removes every label", () => {
    const both = withMenuLabelIn({
      intent: withMenuLabel(intent, LABEL),
      language: "hi",
      label: "धीमा काम",
    })

    expect(menuLabelsOf(both)).toEqual({ en: LABEL, hi: "धीमा काम" })
    expect(menuLabelsOf(withMenuLabel(both, "Slow job"))).toEqual({
      en: "Slow job",
      hi: "धीमा काम",
    })
    expect(withMenuLabelIn({ intent: both, language: "hi", label: "" })).toEqual({
      id: "SLOW_JOB",
      buttons: [BUTTON],
      menu_label: { en: LABEL },
    })
    const off = withMenuLabel(both, "")

    expect(off).toEqual({ id: "SLOW_JOB", buttons: [] })
  })

  it("reuses an existing entry from the picker, with its wording", () => {
    const picked = { id: "X", buttons: ["menu.a", "menu.b"] }

    expect(menuButtonOf(picked)).toBe("menu.a")
    expect(withMenuButton({ intent: picked, buttonId: "menu.b" }).buttons).toEqual(["menu.b"])
    expect(withMenuButton({ intent: picked, buttonId: "menu.c" }).buttons).toEqual([
      "menu.c",
      "menu.b",
    ])
    expect(
      withMenuButton({ intent: picked, buttonId: "menu.c", label: "Restart my instance" })
        .menu_label,
    ).toEqual({
      en: "Restart my instance",
    })
  })
})

describe("moving older layout labels into the spec", () => {
  const spec: JsonObject = {
    graph: { id: "compute" },
    intents: [
      { id: "SLOW_JOB", buttons: [BUTTON] },
      { id: "KEEP", buttons: ["menu.keep"], menu_label: { en: "Already here", hi: "यहाँ" } },
      { id: "OFF_MENU", buttons: [] },
    ],
  }

  it("moves each label to its intent, keeps a spec label, and empties the layout key", () => {
    const layout = {
      nodes: { a: { x: 1 } },
      menu_labels: { [BUTTON]: LABEL, "menu.keep": "Old", "menu.gone": "Gone" },
    }
    const moved = migrateMenuLabels({ spec, layout })

    expect(moved.layout).toEqual({ nodes: { a: { x: 1 } } })
    expect(moved.spec.intents).toEqual([
      { id: "SLOW_JOB", buttons: [BUTTON], menu_label: { en: LABEL } },
      { id: "KEEP", buttons: ["menu.keep"], menu_label: { en: "Already here", hi: "यहाँ" } },
      { id: "OFF_MENU", buttons: [] },
    ])
  })

  it("leaves a draft without layout labels as it is", () => {
    const layout = { nodes: {} }
    const same = migrateMenuLabels({ spec, layout })

    expect(same.spec).toBe(spec)
    expect(same.layout).toBe(layout)
    expect(migrateMenuLabels({ spec, layout: null })).toEqual({ spec, layout: null })
  })
})

describe("live menu entries", () => {
  const entries = liveMenuEntries([
    {
      graphId: "compute",
      title: "Slow job",
      spec: {
        intents: [
          { buttons: [BUTTON], menu_label: { en: LABEL } },
          { buttons: [BUTTON, "menu.restart_node"] },
        ],
      },
    },
    { graphId: "usage", title: "Usage", spec: { intents: [{ buttons: ["menu.restart_node"] }] } },
  ])

  it("one entry per button per workflow, labelled as typed or as words", () => {
    expect(entries.map((e) => [e.graphId, e.label])).toEqual([
      ["compute", LABEL],
      ["compute", "Restart node"],
      ["usage", "Restart node"],
    ])
  })

  it("flags a look-alike label in another workflow, not a shared entry or the same workflow", () => {
    expect(
      entryUsing({ label: "report slow  job/memory issue", entries, graphId: "other" })?.graphId,
    ).toBe("compute")
    expect(entryUsing({ label: LABEL, entries, graphId: "compute" })).toBeUndefined()
    expect(
      entryUsing({
        label: "Restart node",
        entries,
        graphId: "usage",
        buttonId: "menu.restart_node",
      }),
    ).toBeUndefined()
    expect(entryUsing({ label: "", entries, graphId: "other" })).toBeUndefined()
  })
})

describe("plain diff", () => {
  const a: JsonObject = {
    graph: { id: "g", version: 1 },
    intents: [{ id: "A" }],
    nodes: {
      tell: { type: "MESSAGE", title: "Tell ticket number", message: "ticket", next: "end" },
      end: { type: "COMPLETE", outcome: "DONE" },
    },
    responses: { ticket: { text: { en: { default: "Your ticket is {{ ctx.d }}" } } } },
  }
  const b: JsonObject = {
    ...a,
    graph: { id: "g", version: 2 },
    intents: [{ id: "B" }],
    nodes: {
      ...objectAt(a.nodes, "nodes"),
      ask: { type: "MESSAGE", title: "Ask for feedback", message: "ticket", next: "end" },
    },
    responses: { ticket: { text: { en: { default: "Ticket {{ ctx.d }} is raised" } } } },
  }
  const diff = diffDocuments({ a, b })
  const changes = plainChanges({ diff, a, b })

  it("names cards, messages and settings in words, never ids or the version bump", () => {
    const texts = changes.map((c) => c.text)

    expect(texts).toContain("Added ‘Ask for feedback’")
    expect(texts).toContain("How customers start it changed")
    expect(texts.some((t) => t.startsWith("The message in ‘Tell ticket number’"))).toBe(true)
    expect(texts.join(" ")).not.toMatch(/version|responses|ask\b|tell\b/)
  })

  it("shows the wording before and after, and marks the card whose message changed", () => {
    const message = defined(
      changes.find((c) => c.before !== undefined),
      "change with a before value",
    )

    expect(message.before).toBe("Your ticket is {{ ctx.d }}")
    expect(message.after).toBe("Ticket {{ ctx.d }} is raised")
    expect(cardsWithChangedMessages(changes, diff)).toEqual(["tell"])
  })

  it("reads wording from English first, else instructions; labels the sides", () => {
    expect(wordingOf({ responses: { r: { text: { hi: { default: "नमस्ते" } } } } }, "r")).toBe("नमस्ते")
    expect(wordingOf({ responses: { r: { instructions: "Be kind" } } }, "r")).toBe("Be kind")
    expect(sideLabel("draft")).toBe("your draft")
    expect(sideLabel(2)).toBe("version 2")
  })
})

describe("test summary", () => {
  it("says who, what they say and tap, updates, time and the expected ending", () => {
    const scenario: JsonObject = {
      fixture: "healthy",
      contact: { mobile: "5550100001" },
      script: [
        { user: "my job is slow" },
        { user: { button: "choice.yes" } },
        { event: {} },
        { event: {} },
        { advance: "PT1H" },
      ],
      assert: { outcome: "TICKET_OPENED" },
    }
    const summary = scenarioSummary(scenario, {
      customers: [{ fixture: "healthy", user_key: "5550100001", label: "Ravi" }],
    })

    expect(summary).toBe(
      "Ravi · says ‘my job is slow’ · taps Yes · 2 updates · time passes · should end: Ticket opened",
    )
  })

  it("shortens long messages and uses answer labels when known", () => {
    const summary = scenarioSummary(
      { script: [{ user: "x".repeat(60) }, { user: { button: "choice.slow_job" } }] },
      { customers: [], answerLabel: (v) => (v === "choice.slow_job" ? "Slow job" : null) },
    )

    expect(summary).toBe(`says ‘${"x".repeat(39)}…’ · taps Slow job`)
  })
})

describe("derived part interface", () => {
  const part: JsonObject = {
    graph: { id: "p", kind: "SUBGRAPH" },
    context: { ticket: { type: "Ticket" } },
    interface: { inputs: { account_id: { type: "AccountId", required: true } }, outcomes: ["OLD"] },
    nodes: {
      look: { type: "ACT", input: { account_id: "input.account_id", region: "input.region" } },
      ok: {
        type: "COMPLETE",
        outcome: "OPENED",
        output: { ticket: "ctx.ticket", note: "input.account_id" },
      },
      no: { type: "COMPLETE", outcome: "REFUSED" },
    },
  }

  it("outcomes from Finish cards, outputs from what they return, inputs from what cards read", () => {
    expect(inputsRead(part)).toEqual(["account_id", "region"])
    const derived = derivedInterface(part)

    expect(derived.outcomes).toEqual(["OPENED", "REFUSED"])
    expect(derived.inputs).toEqual({
      account_id: { type: "AccountId", required: true },
      region: { type: "string", required: true },
    })
    expect(derived.outputs).toEqual({
      ticket: { type: "Ticket", required: false },
      note: { type: "AccountId", required: false },
    })
  })

  it("leaves root workflows and unchanged parts as they are", () => {
    const root = { ...part, graph: { id: "r", kind: "ROOT" } }

    expect(withDerivedInterface(root)).toBe(root)
    const once = withDerivedInterface(part)

    expect(once).not.toBe(part)
    expect(withDerivedInterface(once)).toBe(once)
  })
})

const label = (c: string) => c.toLowerCase()

describe("business refusal in the test chat", () => {
  const report: PreviewTraversal = {
    ...traversalReport({}, [
      visit({ graph: "g@1", node_id: "check", edge_label: "business_error.CASE_PENDING" }),
      visit({ graph: "g@1", node_id: "tell", edge_label: "next" }),
    ]),
    tool_calls: [
      {
        node_id: "check",
        tool: "gpucloud.check_ticket",
        visit_seq: 0,
        op_class: "READ",
        status: "OK",
        outcome: null,
        at: "2026-01-01T00:00:00Z",
        latency_ms: null,
        mock: true,
      },
    ],
  }
  const tools = new Map([
    [
      "gpucloud.check_ticket",
      { business_error_labels: { CASE_PENDING: "a hardware case is pending" } },
    ],
  ])

  it("finds the last refusal with the catalog label, else the code in words", () => {
    expect(refusalOf(report, tools)).toEqual({
      graph: "g@1",
      nodeId: "check",
      code: "CASE_PENDING",
      label: "a hardware case is pending",
    })
    expect(refusalOf(report, new Map())?.label).toBe("Case pending")
    expect(refusalOf(null, tools)).toBeNull()
    expect(reasonLabel("X_Y", { business_error_labels: { X_Y: "  " } })).toBe("X y")
  })

  it("words the exits that matter and stays silent on plumbing", () => {
    expect(exitWords("business_error.CASE_PENDING", label)).toBe("said: case_pending")
    expect(exitWords("choice.slow_job", label)).toBe("answered: slow job")
    expect(exitWords("timeout", label)).toBe("the time ran out")
    expect(exitWords("next", label)).toBeNull()
    expect(exitWords(null, label)).toBeNull()
  })
})
